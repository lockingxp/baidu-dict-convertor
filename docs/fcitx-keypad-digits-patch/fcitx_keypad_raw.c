/*
 * fcitx_keypad_raw.c
 * For fcitx4: when a NumPad digit (KP_0..KP_9) arrives while the pinyin engine
 * holds raw preedit characters, commit that raw buffer FIRST, then let the
 * NumPad digit be forwarded as a literal digit. This preserves input order
 * (g + KP_1 + y + KP_2 -> "g1y2", win + KP_1 + KP_0 -> "win10") instead of
 * reordering digits ahead of letters ("12gy" / "10win").
 *
 * Main-keyboard digits (0x30..0x39) are untouched and still select candidates.
 * Build: gcc -shared -fPIC -O2 -o fcitx_keypad_raw.so fcitx_keypad_raw.c -ldl
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <string.h>

typedef void FcitxInstance;
typedef void FcitxInputContext;
typedef unsigned int FcitxKeySym;
typedef int INPUT_RETURN_VALUE;
typedef int FcitxKeyEventType; /* FCITX_PRESS_KEY = 0, FCITX_RELEASE_KEY = 1 */

typedef INPUT_RETURN_VALUE (*process_key_fn)(FcitxInstance *, FcitxKeyEventType,
                                             unsigned long, FcitxKeySym, unsigned int);
typedef FcitxInputContext *(*get_current_ic_fn)(FcitxInstance *);
typedef void *(*get_input_state_fn)(FcitxInstance *);
typedef char *(*get_raw_input_buffer_fn)(void *);
typedef void (*commit_string_fn)(FcitxInstance *, FcitxInputContext *, const char *);
typedef void (*reset_input_fn)(FcitxInstance *);

INPUT_RETURN_VALUE FcitxInstanceProcessKey(FcitxInstance *instance,
                                           FcitxKeyEventType event,
                                           unsigned long timestamp,
                                           FcitxKeySym sym,
                                           unsigned int state)
{
    static process_key_fn real_process = NULL;
    static get_current_ic_fn fn_get_ic = NULL;
    static get_input_state_fn fn_get_state = NULL;
    static get_raw_input_buffer_fn fn_get_raw = NULL;
    static commit_string_fn fn_commit = NULL;
    static reset_input_fn fn_reset = NULL;

    if (!real_process) {
        real_process   = (process_key_fn)dlsym(RTLD_NEXT, "FcitxInstanceProcessKey");
        fn_get_ic      = (get_current_ic_fn)dlsym(RTLD_NEXT, "FcitxInstanceGetCurrentIC");
        fn_get_state   = (get_input_state_fn)dlsym(RTLD_NEXT, "FcitxInstanceGetInputState");
        fn_get_raw     = (get_raw_input_buffer_fn)dlsym(RTLD_NEXT, "FcitxInputStateGetRawInputBuffer");
        fn_commit      = (commit_string_fn)dlsym(RTLD_NEXT, "FcitxInstanceCommitString");
        fn_reset       = (reset_input_fn)dlsym(RTLD_NEXT, "FcitxInstanceResetInput");
    }

    /* KP_0..KP_9 = 0xffb0..0xffb9; only on key press with no modifiers */
    if (event == 0 && state == 0 && sym >= 0xffb0 && sym <= 0xffb9 &&
        real_process && fn_get_ic && fn_get_state && fn_get_raw && fn_commit && fn_reset) {
        void *input = fn_get_state(instance);
        char *raw = input ? fn_get_raw(input) : NULL;
        if (raw && raw[0] != '\0') {
            fn_commit(instance, fn_get_ic(instance), raw);
            fn_reset(instance);
        }
    }

    return real_process(instance, event, timestamp, sym, state);
}
