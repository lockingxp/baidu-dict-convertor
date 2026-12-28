/*
 * fcitx_keypad_raw.c
 *
 * For fcitx4. Two fixes when a pinyin engine holds raw preedit characters:
 *
 * 1) NumPad digits (KP_0..KP_9, 0xffb0..0xffb9, no modifiers): commit the raw
 *    buffer FIRST, then let the NumPad digit be processed as a literal digit.
 *    This preserves input order (g + KP_1 + y + KP_2 -> "g1y2",
 *    win + KP_1 + KP_0 -> "win10") instead of reordering digits ahead of
 *    letters ("12gy" / "10win"). Main-keyboard digits are untouched and still
 *    select candidates.
 *
 * 2) Uppercase ASCII letters (Shift+letter or CapsLock letter, sym 'A'..'Z',
 *    no Ctrl/Alt/Mod1/Mod3/Mod4/Mod5 modifiers): commit the raw buffer first,
 *    then return IRV_TO_PROCESS (0) so the raw key event is forwarded to the
 *    client and the uppercase letter is preserved verbatim. Without this,
 *    Google Pinyin lowercases every letter that passes through its raw buffer
 *    (K -> k), breaking case-sensitive captchas / passwords.
 *
 * In both cases, after CommitString + ResetInput we MUST call
 * FcitxUICloseInputWindow: fcitx's own standard reset sequence
 * (FcitxInstanceProcessInputReturnValue) is
 *   CommitString -> CleanInputWindow -> UIUpdateInputWindow ->
 *   ResetInput -> UICloseInputWindow
 * and skipping UICloseInputWindow leaves a stale candidate window whose
 * preedit/candidate list is already empty, so Space/Backspace/Enter do
 * nothing and the popup cannot be dismissed.
 *
 * Build: gcc -shared -fPIC -O2 -o fcitx_keypad_raw.so fcitx_keypad_raw.c -ldl
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stddef.h>

typedef void FcitxInstance;
typedef void FcitxInputContext;
typedef unsigned int FcitxKeySym;
typedef int INPUT_RETURN_VALUE;
typedef int FcitxKeyEventType; /* FCITX_PRESS_KEY = 0, FCITX_RELEASE_KEY = 1 */

#define IRV_TO_PROCESS 0
#define KP_DIGIT_MIN 0xffb0
#define KP_DIGIT_MAX 0xffb9
/* Shift(0x1) | Lock/CapsLock(0x2) | Mod2/NumLock(0x10) are allowed on letters */
#define ALLOWED_MODIFIERS 0x13

typedef INPUT_RETURN_VALUE (*process_key_fn)(FcitxInstance *, FcitxKeyEventType,
                                             unsigned long, FcitxKeySym, unsigned int);
typedef FcitxInputContext *(*get_current_ic_fn)(FcitxInstance *);
typedef void *(*get_input_state_fn)(FcitxInstance *);
typedef char *(*get_raw_input_buffer_fn)(void *);
typedef void (*commit_string_fn)(FcitxInstance *, FcitxInputContext *, const char *);
typedef void (*reset_input_fn)(FcitxInstance *);
typedef void (*close_input_window_fn)(FcitxInstance *);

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
    static close_input_window_fn fn_close_ui = NULL;

    if (!real_process) {
        real_process   = (process_key_fn)dlsym(RTLD_NEXT, "FcitxInstanceProcessKey");
        fn_get_ic      = (get_current_ic_fn)dlsym(RTLD_NEXT, "FcitxInstanceGetCurrentIC");
        fn_get_state   = (get_input_state_fn)dlsym(RTLD_NEXT, "FcitxInstanceGetInputState");
        fn_get_raw     = (get_raw_input_buffer_fn)dlsym(RTLD_NEXT, "FcitxInputStateGetRawInputBuffer");
        fn_commit      = (commit_string_fn)dlsym(RTLD_NEXT, "FcitxInstanceCommitString");
        fn_reset       = (reset_input_fn)dlsym(RTLD_NEXT, "FcitxInstanceResetInput");
        fn_close_ui    = (close_input_window_fn)dlsym(RTLD_NEXT, "FcitxUICloseInputWindow");
    }

    if (event == 0 && real_process && fn_get_ic && fn_get_state &&
        fn_get_raw && fn_commit && fn_reset && fn_close_ui) {
        int is_kp = (state == 0 && sym >= KP_DIGIT_MIN && sym <= KP_DIGIT_MAX);
        int is_upper = (sym >= 'A' && sym <= 'Z' && (state & ~ALLOWED_MODIFIERS) == 0);

        if (is_kp || is_upper) {
            void *input = fn_get_state(instance);
            char *raw = input ? fn_get_raw(input) : NULL;
            if (raw && raw[0] != '\0') {
                fn_commit(instance, fn_get_ic(instance), raw);
                fn_reset(instance);
                fn_close_ui(instance);
            }
            if (is_upper) {
                /* Forward raw Shift/CapsLock letter to client, keep case. */
                return IRV_TO_PROCESS;
            }
        }
    }

    return real_process(instance, event, timestamp, sym, state);
}
