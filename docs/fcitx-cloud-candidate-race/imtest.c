/***************************************************************************
 * fcitx 数字选词 bug 隔离测试应用
 * - GtkEntry 自动聚焦
 * - 每次内容变化输出 CONTENT: <text> 到 stdout
 * - prgname 默认 "imtest"（snooper 路径）；传参 --chrome 匹配 NO_SNOOPER_APPS
 *   正则（.*chrome.*）强制走 filter_keypress 路径（与 Edge 实测一致）
 ***************************************************************************/
#include <gtk/gtk.h>
#include <string.h>

static void on_changed(GtkEditable *editable, gpointer data) {
    const char *text = gtk_entry_get_text(GTK_ENTRY(editable));
    g_print("CONTENT: [%s]\n", text);
    fflush(stdout);
}

static void activate(GtkApplication *app, gpointer user_data) {
    GtkWidget *win = gtk_application_window_new(app);
    gtk_window_set_title(GTK_WINDOW(win), "IMTEST");
    gtk_window_set_default_size(GTK_WINDOW(win), 700, 120);

    GtkWidget *entry = gtk_entry_new();
    gtk_container_add(GTK_CONTAINER(win), entry);
    g_signal_connect(entry, "changed", G_CALLBACK(on_changed), NULL);
    gtk_widget_show_all(win);
    gtk_entry_grab_focus_without_selecting(GTK_ENTRY(entry));
}

int main(int argc, char **argv) {
    /* 手动摘除 --chrome，避免 GApplication 选项解析报错 */
    int real_argc = 1;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--chrome") == 0)
            g_set_prgname("chrome-imtest");
        else
            argv[real_argc++] = argv[i];
    }
    argv[real_argc] = NULL;

    GtkApplication *app =
        gtk_application_new("org.fcitxfix.imtest", G_APPLICATION_NON_UNIQUE);
    g_signal_connect(app, "activate", G_CALLBACK(activate), NULL);
    int r = g_application_run(G_APPLICATION(app), real_argc, argv);
    g_object_unref(app);
    return r;
}
