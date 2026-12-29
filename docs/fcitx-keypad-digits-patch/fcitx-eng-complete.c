/*
 * fcitx-eng-complete.c
 *
 * Baidu-style automatic English word completion on top of fcitx4 + Google
 * Pinyin.  When the raw input buffer holds pure ASCII letters, replace the
 * Chinese pinyin candidate list with prefix completions from hunspell's
 * en_US.dic.  Selecting a completion commits the English word and returns
 * the IM to Chinese state.
 *
 * Loaded BEFORE fcitx-keypad-raw.so via LD_PRELOAD, so the hook chain is:
 *     eng-complete -> keypad-raw -> libfcitx-core (original)
 *
 * Build: gcc -shared -fPIC -O2 -Wall -o fcitx-eng-complete.so \
 *             fcitx-eng-complete.c -ldl
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>

typedef void FcitxInstance;
typedef void FcitxInputState;
typedef void FcitxCandidateList;
typedef unsigned int FcitxKeySym;
typedef int INPUT_RETURN_VALUE;

/* INPUT_RETURN_VALUE flags (fcitx4 ime.h) */
#define IRV_FLAG_BLOCK_FOLLOWING_PROCESS (1 << 0)
#define IRV_FLAG_PENDING_COMMIT_STRING   (1 << 3)
#define IRV_FLAG_DO_PHRASE_TIPS          (1 << 9)
#define IRV_COMMIT_STRING (IRV_FLAG_PENDING_COMMIT_STRING | IRV_FLAG_DO_PHRASE_TIPS)

/* FcitxCandidateWord layout (verified by disassembling googlepinyin):
 *   +0x00 char *word
 *   +0x08 char *extra
 *   +0x10 INPUT_RETURN_VALUE (*callback)(void *priv, void *cand)
 *   +0x18 int flags (googlepinyin uses 6)
 *   +0x20 void *priv  (passed as callback arg 1)
 *   +0x28 void *priv2
 *   stride 0x30
 */

typedef INPUT_RETURN_VALUE (*process_key_fn)(FcitxInstance *, int,
                                             unsigned long, FcitxKeySym,
                                             unsigned int);
typedef void *(*get_input_state_fn)(FcitxInstance *);
typedef const char *(*get_raw_buf_fn)(FcitxInputState *);
typedef int (*get_raw_buf_size_fn)(FcitxInputState *);
typedef char *(*get_output_string_fn)(FcitxInputState *);
typedef FcitxCandidateList *(*get_cand_list_fn)(FcitxInputState *);
typedef void (*reset_list_fn)(FcitxCandidateList *);
typedef void (*append_fn)(FcitxCandidateList *, void *);
typedef void (*ui_update_fn)(FcitxInstance *);

static process_key_fn       real_process_key = NULL;
static get_input_state_fn   real_get_state   = NULL;
static get_raw_buf_fn       real_get_buf     = NULL;
static get_raw_buf_size_fn  real_get_size    = NULL;
static get_output_string_fn real_get_output  = NULL;
static get_cand_list_fn     real_get_list    = NULL;
static reset_list_fn        real_reset_list  = NULL;
static append_fn            real_append      = NULL;
static ui_update_fn         real_ui_update   = NULL;

/* ---- English word index ---- */
static char **eng_words = NULL;
static int    eng_word_count = 0;
static int    eng_capacity = 0;

static int eng_cmp(const void *a, const void *b)
{
    return strcmp(*(const char **)a, *(const char **)b);
}

static void eng_add_line(const char *line)
{
    int len = (int)strlen(line);
    if (len < 2) return;
    for (int i = 0; i < len; i++) {
        char c = line[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z'))) return;
    }
    char *word = malloc((size_t)len + 1);
    if (!word) return;
    for (int i = 0; i < len; i++)
        word[i] = (char)tolower((unsigned char)line[i]);
    word[len] = '\0';
    if (eng_word_count < eng_capacity)
        eng_words[eng_word_count++] = word;
    else
        free(word);
}

static void eng_load(void)
{
    FILE *f = fopen("/usr/share/hunspell/en_US.dic", "r");
    if (!f) return;
    char line[256];
    int count;
    if (fscanf(f, "%d\n", &count) != 1) { fclose(f); return; }
    eng_capacity = count + 4096;
    eng_words = malloc((size_t)eng_capacity * sizeof(char *));
    if (!eng_words) { fclose(f); return; }
    eng_word_count = 0;
    while (fgets(line, sizeof(line), f)) {
        char *nl = strchr(line, '\n');
        if (nl) *nl = '\0';
        char *slash = strchr(line, '/');
        if (slash) *slash = '\0';
        eng_add_line(line);
    }
    fclose(f);

    /* Tech / AI / computer vocabulary (workbuddy, llm, gpu, ...) */
    f = fopen("/home/user/.local/share/fcitx-keypad-patch/eng_extra.txt", "r");
    if (f) {
        while (fgets(line, sizeof(line), f)) {
            char *nl = strchr(line, '\n');
            if (nl) *nl = '\0';
            eng_add_line(line);
        }
        fclose(f);
    }

    qsort(eng_words, (size_t)eng_word_count, sizeof(char *), eng_cmp);
    /* de-duplicate in place */
    int w = 0;
    for (int i = 0; i < eng_word_count; i++) {
        if (w > 0 && strcmp(eng_words[w - 1], eng_words[i]) == 0) {
            free(eng_words[i]);
        } else {
            eng_words[w++] = eng_words[i];
        }
    }
    eng_word_count = w;
}

static int is_pure_ascii_letters(const char *buf, int len)
{
    if (len <= 0) return 0;
    for (int i = 0; i < len; i++) {
        char c = buf[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')))
            return 0;
    }
    return 1;
}

/* Candidate choose callback: fcitx passes (cw->priv, cw).
 * Write the English word into the input state's OutputString and return
 * IRV_COMMIT_STRING so libfcitx-core commits it and resets input. */
static INPUT_RETURN_VALUE eng_choose(void *arg, void *cand)
{
    (void)arg;
    if (!cand || !real_get_output || !real_get_state) return 1;
    const char *word = *(const char **)cand; /* cw->word @0 */
    FcitxInputState *st = real_get_state((FcitxInstance *)arg);
    char *out = st ? real_get_output(st) : NULL;
    if (out && word) {
        strncpy(out, word, 299);
        out[299] = '\0';
    }
    return IRV_COMMIT_STRING;
}

static void eng_inject(FcitxInstance *instance, FcitxInputState *state,
                       const char *buf, int buf_len)
{
    if (buf_len < 1 || !eng_words || eng_word_count == 0) return;

    char prefix[256];
    int n = buf_len < 255 ? buf_len : 255;
    for (int i = 0; i < n; i++)
        prefix[i] = (char)tolower((unsigned char)buf[i]);
    prefix[n] = '\0';

    int lo = 0, hi = eng_word_count;
    while (lo < hi) {
        int mid = (lo + hi) / 2;
        if (strncmp(eng_words[mid], prefix, (size_t)n) < 0)
            lo = mid + 1;
        else
            hi = mid;
    }

    char *matches[10];
    int match_count = 0;
    for (int i = lo; i < eng_word_count && match_count < 10; i++) {
        if (strncmp(eng_words[i], prefix, (size_t)n) != 0) break;
        matches[match_count++] = eng_words[i];
    }
    if (match_count == 0) return;

    FcitxCandidateList *list = real_get_list(state);
    if (!list) return;
    real_reset_list(list); /* clear pinyin candidates, keep list config */

    for (int i = 0; i < match_count; i++) {
        char cw[0x30];
        memset(cw, 0, sizeof(cw));
        char *word = strdup(matches[i]);
        if (!word) break;
        *(char **)(cw + 0x00) = word;                  /* word */
        *(INPUT_RETURN_VALUE (**)(void *, void *))(cw + 0x10) = eng_choose;
        *(int *)(cw + 0x18) = 6;                       /* flags */
        *(void **)(cw + 0x20) = instance;              /* priv (arg 1) */
        real_append(list, cw);
    }

    real_ui_update(instance);
}

/* Correct fcitx4 signature (ime.h):
 * INPUT_RETURN_VALUE FcitxInstanceProcessKey(FcitxInstance*, FcitxKeyEventType,
 *                          unsigned long timestamp, FcitxKeySym sym, unsigned int state) */
int FcitxInstanceProcessKey(FcitxInstance *instance, int event,
                            unsigned long timestamp, FcitxKeySym sym,
                            unsigned int state)
{
    /* Inject BEFORE the engine runs: fcitx handles digit-key candidate
       selection inside ProcessKey, so the English candidates must already
       be in the list when a digit key arrives. */
    if (event == 0 && real_get_state && real_get_buf && real_get_size) {
        FcitxInputState *input = real_get_state(instance);
        if (input) {
            const char *buf = real_get_buf(input);
            int len = real_get_size(input);
            if (len > 0 && buf && is_pure_ascii_letters(buf, len))
                eng_inject(instance, input, buf, len);
        }
    }

    int ret = real_process_key(instance, event, timestamp, sym, state);

    /* Inject again AFTER the engine runs: the engine rebuilds the candidate
       list from the pinyin table on each letter, so restore the English
       completions for display. */
    if (event == 0 && real_get_state && real_get_buf && real_get_size) {
        FcitxInputState *input = real_get_state(instance);
        if (input) {
            const char *buf = real_get_buf(input);
            int len = real_get_size(input);
            if (len > 0 && buf && is_pure_ascii_letters(buf, len))
                eng_inject(instance, input, buf, len);
        }
    }

    return ret;
}

__attribute__((constructor))
static void eng_complete_init(void)
{
    void *h = dlopen("libfcitx-core.so.0", RTLD_NOW | RTLD_GLOBAL);
    if (!h) return;

    real_process_key = dlsym(RTLD_NEXT, "FcitxInstanceProcessKey");
    real_get_state   = dlsym(h, "FcitxInstanceGetInputState");
    real_get_buf     = dlsym(h, "FcitxInputStateGetRawInputBuffer");
    real_get_size    = dlsym(h, "FcitxInputStateGetRawInputBufferSize");
    real_get_output  = dlsym(h, "FcitxInputStateGetOutputString");
    real_get_list    = dlsym(h, "FcitxInputStateGetCandidateList");
    real_reset_list  = dlsym(h, "FcitxCandidateWordReset");
    real_append      = dlsym(h, "FcitxCandidateWordAppend");
    real_ui_update   = dlsym(h, "FcitxUIUpdateInputWindow");

    if (!real_process_key || !real_get_state || !real_get_buf ||
        !real_get_size || !real_get_output || !real_get_list ||
        !real_reset_list || !real_append || !real_ui_update)
        return;

    eng_load();
}
