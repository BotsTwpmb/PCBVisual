#include <stdbool.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#include "esp_log.h"
#include "lvgl.h"

#include "status_view.h"

#define INK 0xEFF3F5
#define MUTED 0xA4AEB8
#define ACCENT 0x9BC5FF
#define GREEN 0x7CE2C3
#define AMBER 0xFFCB82
#define RED 0xFF9298
#define BLUE 0xA9C7F3
#define TASK_WAIT 0xFFD17A
#define TASK_RUN 0x72CFFF
#define TASK_DONE 0xE1B4FB
#define BACKGROUND 0x101216
#define SURFACE 0x191D23
#define RAISED 0x202A2C
#define RULE 0x303843
#define SELECTED 0x293D59
#define USAGE_SURFACE 0x1C293A
#define GLOW_WIDTH 18

LV_FONT_DECLARE(pcbv_font_cjk_18);

static lv_obj_t *dashboard, *agents, *details;
static int page_index;
static cJSON *current_snapshot;
enum task_view { CODEX, CLAUDE, AGY, MAC, TASK_VIEW_COUNT };
static enum task_view task_view;
static bool show_usd;
static char selected_date[11];
static char day_dates[7][11];
static lv_obj_t *view_options[TASK_VIEW_COUNT], *metric_options[2];
static lv_obj_t *task_heading, *task_dots[6], *waiting_rows[6], *activity_chip, *activity_caption;
static lv_obj_t *usage_caption, *usage_day, *day_options[7], *day_labels[7];
static lv_obj_t *task_glow[4];
static lv_obj_t *connection, *battery, *weekly, *quota_meter, *reset_at, *tokens, *balance;
static lv_obj_t *balance_currency;
static lv_obj_t *clock_values[2], *clock_captions[2];
static lv_obj_t *cpu_meter, *memory_meter;
static lv_obj_t *days[7], *cpu, *memory, *memory_gb, *network, *processes[6], *task_count;
static lv_obj_t *task_titles[6], *task_states[6], *task_times[6];
static lv_obj_t *cost_date[7], *cost_tokens[7], *cost_usd[7];
static lv_obj_t *quota_names[6], *quota_values[6], *quota_resets[6], *quota_bars[6];
static lv_obj_t *quota_source;
static lv_obj_t *claude_source;
static lv_obj_t *claude_values[2], *claude_resets[2], *claude_meters[2];
static lv_obj_t *home_claude_values[2], *home_claude_meter, *home_claude_sample;
static lv_obj_t *home_agy_values[4];
static lv_obj_t *claude_tokens, *claude_token_caption, *claude_cost_usd;
static lv_obj_t *agy_tokens, *agy_token_caption, *agy_cost_usd;
static lv_obj_t *agent_count[2], *agent_titles[2][5], *agent_states[2][5], *agent_waiting[2][5];
static lv_obj_t *agent_tokens[2], *agent_token_caption[2], *agent_cost[2], *process_cpu[6];
static lv_obj_t *disk_percent, *disk_used, *disk_free, *disk_bar;
static lv_obj_t *song, *artist, *song_state, *song_time, *song_progress;
static double song_elapsed, song_duration, playback_rate;
static uint32_t song_sample_tick;
static bool song_has_progress, song_estimated;

static void render_task_list(void);
static void render_usage(void);

static lv_obj_t *label(lv_obj_t *parent, int x, int y, int width, const lv_font_t *font, uint32_t color)
{
    lv_obj_t *object = lv_label_create(parent);
    lv_obj_set_pos(object, x, y);
    lv_obj_set_width(object, width);
    lv_obj_set_height(object, font->line_height + 2);
    lv_label_set_long_mode(object, LV_LABEL_LONG_CLIP);
    lv_obj_set_style_text_font(object, font, 0);
    lv_obj_set_style_text_color(object, lv_color_hex(color), 0);
    return object;
}

static lv_obj_t *aligned_label(lv_obj_t *parent, int x, int y, int width, const lv_font_t *font, uint32_t color)
{
    lv_obj_t *object = label(parent, x, y, width, font, color);
    lv_obj_set_style_text_align(object, LV_TEXT_ALIGN_RIGHT, 0);
    return object;
}

static lv_obj_t *rule(lv_obj_t *parent, int x, int y, int width, int height)
{
    lv_obj_t *line = lv_obj_create(parent);
    lv_obj_remove_style_all(line);
    lv_obj_remove_flag(line, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_pos(line, x, y);
    lv_obj_set_size(line, width, height);
    lv_obj_set_style_bg_color(line, lv_color_hex(RULE), 0);
    lv_obj_set_style_bg_opa(line, LV_OPA_COVER, 0);
    return line;
}

static void text(lv_obj_t *object, const char *value)
{
    if (strcmp(lv_label_get_text(object), value) != 0) lv_label_set_text(object, value);
}

static void format(lv_obj_t *object, const char *fmt, ...)
{
    char value[320];
    va_list args;
    va_start(args, fmt);
    vsnprintf(value, sizeof value, fmt, args);
    va_end(args);
    text(object, value);
}

static void visible(lv_obj_t *object, bool show)
{
    if (show == !lv_obj_has_flag(object, LV_OBJ_FLAG_HIDDEN)) return;
    if (show) lv_obj_remove_flag(object, LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(object, LV_OBJ_FLAG_HIDDEN);
}

static void meter(lv_obj_t *object, int value)
{
    if (lv_bar_get_value(object) != value) lv_bar_set_value(object, value, LV_ANIM_OFF);
}

static uint32_t quota_color(double remaining)
{
    return remaining > 30 ? GREEN : remaining >= 10 ? AMBER : RED;
}

static void label_color(lv_obj_t *object, uint32_t color)
{
    if (!lv_color_eq(lv_obj_get_style_text_color(object, 0), lv_color_hex(color)))
        lv_obj_set_style_text_color(object, lv_color_hex(color), 0);
}

static void bar_color(lv_obj_t *object, uint32_t color)
{
    if (!lv_color_eq(lv_obj_get_style_bg_color(object, LV_PART_INDICATOR), lv_color_hex(color)))
        lv_obj_set_style_bg_color(object, lv_color_hex(color), LV_PART_INDICATOR);
}

static lv_obj_t *panel(lv_obj_t *page, int x, int y, int width, int height, uint32_t color)
{
    lv_obj_t *object = lv_obj_create(page);
    lv_obj_set_pos(object, x, y);
    lv_obj_set_size(object, width, height);
    lv_obj_set_style_pad_all(object, 0, 0);
    lv_obj_set_style_border_width(object, 1, 0);
    lv_obj_set_style_radius(object, 10, 0);
    lv_obj_set_style_bg_color(object, lv_color_hex(color), 0);
    lv_obj_set_style_border_color(object, lv_color_hex(RULE), 0);
    lv_obj_remove_flag(object, LV_OBJ_FLAG_SCROLLABLE);
    return object;
}

static lv_obj_t *bar(lv_obj_t *parent, int x, int y, int width)
{
    lv_obj_t *object = lv_bar_create(parent);
    lv_obj_set_pos(object, x, y);
    lv_obj_set_size(object, width, 4);
    lv_obj_set_style_bg_color(object, lv_color_hex(RULE), LV_PART_MAIN);
    lv_obj_set_style_bg_color(object, lv_color_hex(ACCENT), LV_PART_INDICATOR);
    return object;
}

static lv_obj_t *glow_strip(lv_obj_t *screen, int x, int y, int width, int height,
                            lv_grad_dir_t direction, bool reverse)
{
    lv_obj_t *strip = lv_obj_create(screen);
    lv_obj_remove_style_all(strip);
    lv_obj_set_pos(strip, x, y);
    lv_obj_set_size(strip, width, height);
    lv_obj_remove_flag(strip, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_CLICK_FOCUSABLE);
    lv_obj_set_style_bg_opa(strip, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_grad_dir(strip, direction, 0);
    lv_obj_set_style_bg_main_opa(strip, reverse ? LV_OPA_TRANSP : LV_OPA_30, 0);
    lv_obj_set_style_bg_grad_opa(strip, reverse ? LV_OPA_30 : LV_OPA_TRANSP, 0);
    visible(strip, false);
    return strip;
}

static void update_song_progress(lv_timer_t *timer)
{
    (void)timer;
    if (!song_has_progress) return;
    double position = song_elapsed + lv_tick_elaps(song_sample_tick) / 1000.0 * playback_rate;
    if (position > song_duration) position = song_duration;
    meter(song_progress, (int)(position / song_duration * 1000));
    const int elapsed = (int)position;
    const int duration = (int)song_duration;
    format(song_time, "%d:%02d / %d:%02d", elapsed / 60, elapsed % 60, duration / 60, duration % 60);
}

static lv_obj_t *page(lv_obj_t *screen)
{
    lv_obj_t *object = lv_obj_create(screen);
    lv_obj_remove_style_all(object);
    lv_obj_set_size(object, 800, 480);
    lv_obj_remove_flag(object, LV_OBJ_FLAG_SCROLLABLE);
    return object;
}

static void set_page(int next)
{
    if (next < 0 || next > 2 || next == page_index) return;
    lv_obj_t *pages[] = {dashboard, agents, details};
    const char *names[] = {"dashboard", "agents", "details"};
    visible(pages[page_index], false);
    visible(pages[next], true);
    page_index = next;
    ESP_LOGI("pcbv", "Touch page: %s", names[next]);
}

static void change_page(lv_event_t *event)
{
    (void)event;
    lv_indev_t *input = lv_indev_active();
    if (!input) return;
    lv_dir_t gesture = lv_indev_get_gesture_dir(input);
    if (gesture == LV_DIR_TOP) set_page(page_index + 1);
    if (gesture == LV_DIR_BOTTOM) set_page(page_index - 1);
}

static void select_page(lv_event_t *event)
{
    set_page((int)(intptr_t)lv_event_get_user_data(event));
}

static void select_task_view(lv_event_t *event)
{
    task_view = (enum task_view)(intptr_t)lv_event_get_user_data(event);
    render_task_list();
}

static void select_metric(lv_event_t *event)
{
    show_usd = (intptr_t)lv_event_get_user_data(event) != 0;
    render_usage();
}

static void select_day(lv_event_t *event)
{
    int day = (int)(intptr_t)lv_event_get_user_data(event);
    memcpy(selected_date, day_dates[day], sizeof selected_date);
    render_usage();
}

static lv_obj_t *control(lv_obj_t *parent, int x, int y, int width, int height,
                         lv_event_cb_t callback, int value)
{
    lv_obj_t *button = lv_obj_create(parent);
    lv_obj_remove_style_all(button);
    lv_obj_remove_flag(button, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(button, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_pos(button, x, y);
    lv_obj_set_size(button, width, height);
    lv_obj_set_style_radius(button, 7, 0);
    lv_obj_add_event_cb(button, callback, LV_EVENT_CLICKED, (void *)(intptr_t)value);
    return button;
}

static void control_selected(lv_obj_t *button, lv_obj_t *caption, bool selected)
{
    lv_opa_t opacity = selected ? LV_OPA_COVER : LV_OPA_TRANSP;
    if (lv_obj_get_style_bg_opa(button, 0) != opacity) {
        lv_obj_set_style_bg_color(button, lv_color_hex(SELECTED), 0);
        lv_obj_set_style_bg_opa(button, opacity, 0);
    }
    label_color(caption, selected ? ACCENT : MUTED);
}

static lv_obj_t *option(lv_obj_t *parent, int x, int y, int width, int height, const char *name,
                        lv_event_cb_t callback, int value)
{
    lv_obj_t *button = control(parent, x, y, width, height, callback, value);
    lv_obj_t *caption = label(button, 0, (height - lv_font_montserrat_16.line_height) / 2,
                              width, &lv_font_montserrat_16, MUTED);
    lv_obj_set_style_text_align(caption, LV_TEXT_ALIGN_CENTER, 0);
    text(caption, name);
    return button;
}

static void page_navigation(lv_obj_t *parent, int selected)
{
    const char *names[] = {"Overview", "Agents", "Details"};
    rule(parent, 18, 438, 764, 1);
    for (int i = 0; i < 3; i++) {
        lv_obj_t *tab = option(parent, 180 + i * 148, 440, 144, 38, names[i], select_page, i);
        control_selected(tab, lv_obj_get_child(tab, 0), i == selected);
    }
}

void status_view_init(void)
{
    lv_obj_t *screen = lv_screen_active();
    lv_obj_set_style_bg_color(screen, lv_color_hex(BACKGROUND), 0);
    lv_obj_remove_flag(screen, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_event_cb(screen, change_page, LV_EVENT_GESTURE, NULL);
    dashboard = page(screen);
    agents = page(screen);
    details = page(screen);
    visible(agents, false);
    visible(details, false);
    text(label(screen, 18, 20, 160, &lv_font_montserrat_24, INK), "Mac Status");
    const int clock_x[] = {203, 313};
    const char *clock_zones[] = {"PT", "UTC+8"};
    for (int i = 0; i < 2; i++) {
        rule(screen, clock_x[i] - 10, 13, 1, 39);
        clock_captions[i] = label(screen, clock_x[i], 10, 100, &lv_font_montserrat_14, MUTED);
        text(clock_captions[i], clock_zones[i]);
        clock_values[i] = label(screen, clock_x[i], 27, 86, &lv_font_montserrat_20, INK);
    }
    battery = aligned_label(screen, 626, 31, 155, &lv_font_montserrat_14, MUTED);
    connection = aligned_label(screen, 597, 11, 184, &lv_font_montserrat_16, AMBER);
    activity_chip = panel(screen, 526, 13, 146, 28, SURFACE);
    lv_obj_set_style_border_width(activity_chip, 0, 0);
    lv_obj_remove_flag(activity_chip, LV_OBJ_FLAG_CLICKABLE);
    activity_caption = label(activity_chip, 0, 6, 146, &lv_font_montserrat_14, INK);
    lv_obj_set_style_text_align(activity_caption, LV_TEXT_ALIGN_CENTER, 0);

    lv_obj_t *usage = panel(dashboard, 18, 62, 316, 169, USAGE_SURFACE);
    lv_obj_set_style_border_width(usage, 0, 0);
    text(label(usage, 14, 11, 155, &lv_font_montserrat_20, INK), "Codex");
    metric_options[0] = option(usage, 174, 5, 62, 36, "Token", select_metric, 0);
    metric_options[1] = option(usage, 240, 5, 62, 36, "USD", select_metric, 1);
    tokens = label(usage, 14, 43, 118, &lv_font_montserrat_32, INK);
    usage_caption = label(usage, 14, 80, 119, &lv_font_montserrat_14, MUTED);
    rule(usage, 138, 47, 1, 46);
    text(label(usage, 149, 51, 84, &lv_font_montserrat_14, MUTED), "Week left");
    weekly = aligned_label(usage, 235, 44, 67, &lv_font_montserrat_24, ACCENT);
    reset_at = aligned_label(usage, 143, 72, 159, &lv_font_montserrat_14, MUTED);
    quota_meter = bar(usage, 149, 91, 153);
    usage_day = aligned_label(usage, 115, 102, 187, &lv_font_montserrat_14, MUTED);
    rule(usage, 14, 148, 288, 1);
    for (int day = 0; day < 7; day++) {
        day_options[day] = control(usage, 14 + day * 41, 116, 39, 51, select_day, day);
        days[day] = lv_obj_create(day_options[day]);
        lv_obj_remove_style_all(days[day]);
        lv_obj_set_style_bg_opa(days[day], LV_OPA_COVER, 0);
        lv_obj_set_style_radius(days[day], 3, 0);
        lv_obj_remove_flag(days[day], LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
        day_labels[day] = label(day_options[day], 0, 33, 39, &lv_font_montserrat_14, MUTED);
        lv_obj_set_style_text_align(day_labels[day], LV_TEXT_ALIGN_CENTER, 0);
    }

    lv_obj_t *cc = panel(dashboard, 344, 62, 146, 169, SURFACE);
    lv_obj_set_style_border_width(cc, 0, 0);
    lv_obj_add_flag(cc, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(cc, select_page, LV_EVENT_CLICKED, (void *)(intptr_t)1);
    text(label(cc, 12, 12, 110, &lv_font_montserrat_16, INK), "Claude Code");
    text(aligned_label(cc, 119, 11, 15, &lv_font_montserrat_16, ACCENT), ">");
    claude_tokens = label(cc, 12, 31, 122, &lv_font_montserrat_24, INK);
    claude_token_caption = label(cc, 12, 58, 122, &lv_font_montserrat_14, MUTED);
    claude_cost_usd = label(cc, 12, 75, 122, &lv_font_montserrat_14, ACCENT);
    rule(cc, 12, 94, 122, 1);
    home_claude_sample = aligned_label(cc, 35, 96, 99, &lv_font_montserrat_14, AMBER);
    text(label(cc, 12, 111, 73, &lv_font_montserrat_14, MUTED), "Wk used");
    home_claude_values[1] = aligned_label(cc, 83, 111, 51, &lv_font_montserrat_14, INK);
    home_claude_meter = bar(cc, 12, 131, 122);
    text(label(cc, 12, 145, 64, &lv_font_montserrat_14, MUTED), "5h used");
    home_claude_values[0] = aligned_label(cc, 78, 143, 56, &lv_font_montserrat_16, INK);

    lv_obj_t *agy = panel(dashboard, 500, 62, 184, 169, SURFACE);
    lv_obj_set_style_border_width(agy, 0, 0);
    lv_obj_add_flag(agy, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(agy, select_page, LV_EVENT_CLICKED, (void *)(intptr_t)2);
    text(label(agy, 12, 12, 145, &lv_font_montserrat_16, INK), "AGY");
    text(aligned_label(agy, 157, 11, 15, &lv_font_montserrat_16, ACCENT), ">");
    agy_tokens = label(agy, 12, 31, 86, &lv_font_montserrat_24, INK);
    agy_token_caption = aligned_label(agy, 94, 39, 78, &lv_font_montserrat_14, MUTED);
    agy_cost_usd = label(agy, 12, 60, 159, &lv_font_montserrat_14, ACCENT);
    text(label(agy, 12, 79, 150, &lv_font_montserrat_14, MUTED), "Remaining");
    const char *agy_windows[] = {"Gemini 5h", "Gemini wk", "Claude/GPT 5h", "Claude/GPT wk"};
    for (int i = 0; i < 4; i++) {
        int y = 96 + i * 17;
        rule(agy, 12, y - 2, 160, 1);
        text(label(agy, 12, y, 115, &lv_font_montserrat_14, MUTED), agy_windows[i]);
        home_agy_values[i] = aligned_label(agy, 128, y, 44, &lv_font_montserrat_14, INK);
    }
    lv_obj_t *funds = panel(dashboard, 694, 62, 88, 169, SURFACE);
    lv_obj_set_style_border_width(funds, 0, 0);
    text(label(funds, 7, 13, 79, &lv_font_montserrat_14, INK), "DeepSeek");
    balance = label(funds, 9, 52, 70, &lv_font_montserrat_20, INK);
    balance_currency = label(funds, 9, 79, 70, &lv_font_montserrat_14, MUTED);

    lv_obj_t *work = panel(dashboard, 18, 239, 764, 140, SURFACE);
    lv_obj_set_style_border_width(work, 0, 0);
    task_heading = label(work, 14, 14, 175, &lv_font_montserrat_20, INK);
    task_count = aligned_label(work, 191, 17, 169, &lv_font_montserrat_14, MUTED);
    const char *views[] = {"Codex", "Claude", "AGY", "Mac"};
    for (int i = 0; i < TASK_VIEW_COUNT; i++) {
        view_options[i] = option(work, 374 + 94 * i, 4, 90, 36, views[i], select_task_view, i);
    }
    rule(work, 381, 46, 1, 80);
    for (int row = 0; row < 6; row++) {
        int x = row < 3 ? 14 : 390;
        int y = 45 + 29 * (row % 3);
        rule(work, x, y, 360, 1);
        waiting_rows[row] = rule(work, x, y + 1, 360, 28);
        lv_obj_set_style_bg_color(waiting_rows[row], lv_color_hex(0x3B2E1F), 0);
        lv_obj_set_style_radius(waiting_rows[row], 4, 0);
        task_dots[row] = lv_obj_create(work);
        lv_obj_remove_style_all(task_dots[row]);
        lv_obj_remove_flag(task_dots[row], LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
        lv_obj_set_pos(task_dots[row], x, y + 12);
        lv_obj_set_size(task_dots[row], 5, 5);
        lv_obj_set_style_bg_opa(task_dots[row], LV_OPA_COVER, 0);
        lv_obj_set_style_radius(task_dots[row], LV_RADIUS_CIRCLE, 0);
        task_states[row] = label(work, x + 10, y + 6, 85, &lv_font_montserrat_14, MUTED);
        task_titles[row] = label(work, x + 104, y - 2, 186, &pcbv_font_cjk_18, INK);
        lv_label_set_long_mode(task_titles[row], LV_LABEL_LONG_DOT);
        task_times[row] = aligned_label(work, x + 292, y + 6, 68, &lv_font_montserrat_14, MUTED);
    }

    lv_obj_t *metrics = panel(dashboard, 18, 387, 466, 46, SURFACE);
    lv_obj_set_style_border_width(metrics, 0, 0);
    rule(metrics, 109, 6, 1, 34);
    rule(metrics, 255, 6, 1, 34);
    text(label(metrics, 10, 3, 42, &lv_font_montserrat_14, MUTED), "CPU");
    cpu = aligned_label(metrics, 39, 13, 59, &lv_font_montserrat_20, INK);
    cpu_meter = bar(metrics, 10, 39, 88);
    text(label(metrics, 120, 3, 61, &lv_font_montserrat_14, MUTED), "Memory");
    memory = aligned_label(metrics, 193, 1, 51, &lv_font_montserrat_16, INK);
    memory_gb = label(metrics, 120, 20, 115, &lv_font_montserrat_14, MUTED);
    memory_meter = bar(metrics, 120, 39, 124);
    text(label(metrics, 268, 4, 180, &lv_font_montserrat_14, MUTED), "Net up / down");
    network = label(metrics, 268, 23, 186, &lv_font_montserrat_14, INK);

    lv_obj_t *media = panel(dashboard, 494, 387, 288, 46, RAISED);
    lv_obj_set_style_border_width(media, 0, 0);
    song_state = label(media, 10, 4, 69, &lv_font_montserrat_14, ACCENT);
    song = label(media, 82, -4, 196, &pcbv_font_cjk_18, INK);
    lv_label_set_long_mode(song, LV_LABEL_LONG_DOT);
    artist = label(media, 10, 12, 155, &pcbv_font_cjk_18, MUTED);
    lv_label_set_long_mode(artist, LV_LABEL_LONG_DOT);
    song_time = aligned_label(media, 164, 22, 114, &lv_font_montserrat_14, MUTED);
    song_progress = bar(media, 10, 39, 268);
    lv_bar_set_range(song_progress, 0, 1000);
    lv_timer_create(update_song_progress, 250, NULL);

    lv_obj_t *claude_quota = panel(agents, 18, 62, 444, 143, USAGE_SURFACE);
    lv_obj_set_style_border_width(claude_quota, 0, 0);
    text(label(claude_quota, 14, 12, 202, &lv_font_montserrat_20, INK), "Claude Code");
    claude_source = aligned_label(claude_quota, 214, 16, 216, &lv_font_montserrat_14, MUTED);
    rule(claude_quota, 220, 47, 1, 81);

    lv_obj_t *local_usage = panel(agents, 474, 62, 308, 143, SURFACE);
    lv_obj_set_style_border_width(local_usage, 0, 0);
    text(label(local_usage, 14, 12, 230, &lv_font_montserrat_20, INK), "7-day usage");
    rule(local_usage, 14, 43, 280, 1);
    rule(local_usage, 154, 51, 1, 80);

    lv_obj_t *sessions = panel(agents, 18, 213, 764, 220, SURFACE);
    lv_obj_set_style_border_width(sessions, 0, 0);
    rule(sessions, 381, 44, 1, 154);
    for (int i = 0; i < 2; i++) {
        int x = 14 + i * 220;
        text(label(claude_quota, x, 47, 194, &lv_font_montserrat_14, MUTED), i ? "Weekly used" : "5h used");
        claude_values[i] = label(claude_quota, x, 65, 194, &lv_font_montserrat_32, INK);
        claude_meters[i] = bar(claude_quota, x, 106, 194);
        claude_resets[i] = label(claude_quota, x, 119, 194, &lv_font_montserrat_14, MUTED);

        x = 14 + i * 150;
        text(label(local_usage, x, 52, 130, &lv_font_montserrat_14, MUTED), i ? "AGY" : "Claude Code");
        agent_tokens[i] = label(local_usage, x, 73, 130, &lv_font_montserrat_24, INK);
        agent_cost[i] = label(local_usage, x, 104, 130, &lv_font_montserrat_14, ACCENT);
        agent_token_caption[i] = label(local_usage, x, 122, 130, &lv_font_montserrat_14, MUTED);

        x = 14 + i * 376;
        text(label(sessions, x, 13, 218, &lv_font_montserrat_20, INK), i ? "AGY sessions" : "Claude sessions");
        agent_count[i] = aligned_label(sessions, x + 263, 17, 97, &lv_font_montserrat_14, MUTED);
        for (int row = 0; row < 5; row++) {
            int y = 47 + row * 31;
            rule(sessions, x, y, 360, 1);
            agent_waiting[i][row] = rule(sessions, x, y + 1, 360, 30);
            lv_obj_set_style_bg_color(agent_waiting[i][row], lv_color_hex(0x3B2E1F), 0);
            lv_obj_set_style_radius(agent_waiting[i][row], 4, 0);
            agent_states[i][row] = label(sessions, x + 8, y + 7, 91, &lv_font_montserrat_14, MUTED);
            agent_titles[i][row] = label(sessions, x + 104, y, 248, &pcbv_font_cjk_18, INK);
            lv_label_set_long_mode(agent_titles[i][row], LV_LABEL_LONG_DOT);
        }
    }
    lv_obj_t *antigravity = panel(details, 18, 62, 764, 153, USAGE_SURFACE);
    lv_obj_set_style_border_width(antigravity, 0, 0);
    text(label(antigravity, 14, 11, 247, &lv_font_montserrat_20, INK), "AGY remaining");
    quota_source = aligned_label(antigravity, 538, 15, 212, &lv_font_montserrat_14, MUTED);
    for (int row = 0; row < 6; row++) {
        int y = 38 + 18 * row;
        rule(antigravity, 14, y - 2, 736, 1);
        quota_names[row] = label(antigravity, 14, y, 260, &lv_font_montserrat_14, INK);
        lv_label_set_long_mode(quota_names[row], LV_LABEL_LONG_DOT);
        quota_bars[row] = bar(antigravity, 285, y + 7, 215);
        quota_values[row] = aligned_label(antigravity, 512, y, 77, &lv_font_montserrat_14, INK);
        quota_resets[row] = aligned_label(antigravity, 601, y, 149, &lv_font_montserrat_14, MUTED);
    }

    lv_obj_t *ledger = panel(details, 18, 223, 764, 157, SURFACE);
    lv_obj_set_style_border_width(ledger, 0, 0);
    text(label(ledger, 14, 9, 197, &lv_font_montserrat_20, INK), "Daily tokens");
    text(aligned_label(ledger, 211, 13, 163, &lv_font_montserrat_14, MUTED), "API est.");
    text(label(ledger, 390, 9, 238, &lv_font_montserrat_20, INK), "Mac processes");
    text(aligned_label(ledger, 669, 13, 81, &lv_font_montserrat_14, MUTED), "CPU");
    rule(ledger, 381, 36, 1, 112);
    for (int row = 0; row < 7; row++) {
        int y = 35 + 17 * row;
        rule(ledger, 14, y - 1, 360, 1);
        cost_date[row] = label(ledger, 14, y, 80, &lv_font_montserrat_14, MUTED);
        cost_tokens[row] = aligned_label(ledger, 96, y, 108, &lv_font_montserrat_14, ACCENT);
        cost_usd[row] = aligned_label(ledger, 211, y, 163, &lv_font_montserrat_14, INK);
    }
    for (int row = 0; row < 6; row++) {
        int y = 35 + 19 * row;
        rule(ledger, 390, y - 1, 360, 1);
        processes[row] = label(ledger, 390, y - 6, 282, &pcbv_font_cjk_18, INK);
        lv_label_set_long_mode(processes[row], LV_LABEL_LONG_DOT);
        process_cpu[row] = aligned_label(ledger, 682, y, 68, &lv_font_montserrat_14, MUTED);
    }

    lv_obj_t *disk = panel(details, 18, 388, 764, 45, SURFACE);
    lv_obj_set_style_border_width(disk, 0, 0);
    text(label(disk, 14, 14, 55, &lv_font_montserrat_14, MUTED), "Disk");
    disk_percent = label(disk, 82, 10, 75, &lv_font_montserrat_20, INK);
    disk_bar = bar(disk, 170, 21, 191);
    rule(disk, 385, 8, 1, 29);
    bar_color(disk_bar, ACCENT);
    disk_used = aligned_label(disk, 397, 14, 186, &lv_font_montserrat_14, INK);
    disk_free = aligned_label(disk, 595, 14, 155, &lv_font_montserrat_14, MUTED);
    page_navigation(dashboard, 0);
    page_navigation(agents, 1);
    page_navigation(details, 2);

    task_glow[0] = glow_strip(screen, 0, 0, 800, GLOW_WIDTH, LV_GRAD_DIR_VER, false);
    task_glow[1] = glow_strip(screen, 0, 480 - GLOW_WIDTH, 800, GLOW_WIDTH, LV_GRAD_DIR_VER, true);
    task_glow[2] = glow_strip(screen, 0, 0, GLOW_WIDTH, 480, LV_GRAD_DIR_HOR, false);
    task_glow[3] = glow_strip(screen, 800 - GLOW_WIDTH, 0, GLOW_WIDTH, 480, LV_GRAD_DIR_HOR, true);

    status_view_connection("Bluetooth", false);
    status_view_render(NULL);
}

static bool number(const cJSON *object, const char *key, double *value)
{
    const cJSON *item = cJSON_GetObjectItemCaseSensitive(object, key);
    if (!cJSON_IsNumber(item)) return false;
    *value = item->valuedouble;
    return true;
}

static const char *string(const cJSON *object, const char *key, const char *empty)
{
    const cJSON *item = cJSON_GetObjectItemCaseSensitive(object, key);
    return cJSON_IsString(item) ? item->valuestring : empty;
}

static void rate(char *buf, size_t size, const cJSON *module, const char *key)
{
    double value;
    if (!number(module, key, &value)) snprintf(buf, size, "--");
    else if (value >= 1000000) snprintf(buf, size, "%.1fM", value / 1000000);
    else snprintf(buf, size, "%.0fK", value / 1000);
}

static void compact_tokens(char *out, size_t size, double value)
{
    if (value >= 999.5e6) snprintf(out, size, "%.2fB", value / 1e9);
    else if (value >= 1e6) snprintf(out, size, "%.*fM", value >= 100e6 ? 0 : 1, value / 1e6);
    else if (value >= 999.5e3) snprintf(out, size, "%.1fM", value / 1e6);
    else if (value >= 1e3) snprintf(out, size, "%.*fK", value >= 100e3 ? 0 : 1, value / 1e3);
    else snprintf(out, size, "%.0f", value);
}

static void tokens_text(lv_obj_t *label, double value)
{
    char amount[24];
    compact_tokens(amount, sizeof amount, value);
    text(label, amount);
}

static void compact_usd(char *out, size_t size, double value)
{
    if (value > 0 && value < 0.01) {
        snprintf(out, size, "<$0.01");
        return;
    }
    if (value >= 1e15) {
        snprintf(out, size, "$%.1e", value);
        return;
    }
    const double units[] = {1e12, 1e9, 1e6, 1e3};
    const char suffix[] = "TBMK";
    for (int i = 0; i < 4; i++) {
        if (value >= units[i] * .999995) {
            snprintf(out, size, "$%.2f%c", value / units[i], suffix[i]);
            return;
        }
    }
    snprintf(out, size, "$%.2f", value);
}

static void render_local_tokens(const cJSON *module, lv_obj_t *total, lv_obj_t *caption, lv_obj_t *cost)
{
    double count;
    bool measured = number(module, "total_tokens", &count);
    bool partial = measured && cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(module, "partial"));
    if (measured) tokens_text(total, count);
    else text(total, "N/A");
    text(caption, partial ? "7d partial" : "7d tokens");
    label_color(total, measured ? INK : MUTED);
    label_color(caption, partial ? AMBER : MUTED);
    double usd;
    const bool cost_partial = cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(module, "cost_partial"));
    if (number(module, "usd", &usd)) {
        char amount[24], display[40];
        compact_usd(amount, sizeof amount, usd);
        snprintf(display, sizeof display, "%s %s", cost_partial ? "Known" : "API est.", amount);
        lv_point_t size;
        lv_text_get_size(&size, display, &lv_font_montserrat_14, 0, 0, 800, LV_TEXT_FLAG_NONE);
        if (size.x > lv_obj_get_style_width(cost, 0))
            snprintf(display, sizeof display, "%s%s", cost_partial ? ">=" : "~", amount);
        text(cost, display);
    }
    else text(cost, measured ? "API est. N/A" : "");
    label_color(cost, cost_partial ? AMBER : ACCENT);
}

static void render_usage(void)
{
    const cJSON *codex = cJSON_GetObjectItemCaseSensitive(current_snapshot, "codex");
    const cJSON *usage = cJSON_GetObjectItemCaseSensitive(codex, "token_usage");
    const cJSON *cost = cJSON_GetObjectItemCaseSensitive(current_snapshot, "codex_cost");
    const cJSON *daily = cJSON_GetObjectItemCaseSensitive(show_usd ? cost : usage, "daily");
    const int count = cJSON_GetArraySize(daily);
    const int start = count > 7 ? count - 7 : 0;
    double amounts[7], peak = 0, sum = 0;
    int selected = -1;
    int last = -1;
    bool has_amount = false, any_unpriced = false;
    bool unpriced[7];
    for (int day = 0; day < 7; day++) {
        const cJSON *item = cJSON_GetArrayItem(daily, start + day);
        const char *date = string(item, "date", "");
        snprintf(day_dates[day], sizeof day_dates[day], "%s", strlen(date) == 10 ? date : "");
        if (day_dates[day][0]) {
            last = day;
            if (!strcmp(day_dates[day], selected_date)) selected = day;
        }
        double missing;
        unpriced[day] = show_usd && number(item, "unpriced_requests", &missing) && missing > 0;
        if (!number(item, show_usd ? "usd" : "tokens", &amounts[day]) ||
            (unpriced[day] && amounts[day] <= 0)) amounts[day] = -1;
        if (amounts[day] >= 0) {
            has_amount = true;
            sum += amounts[day];
            if (amounts[day] > peak) peak = amounts[day];
        }
        any_unpriced |= unpriced[day];
    }
    if (selected < 0) selected = last;
    if (selected >= 0) memcpy(selected_date, day_dates[selected], sizeof selected_date);
    for (int i = 0; i < 2; i++) {
        control_selected(metric_options[i], lv_obj_get_child(metric_options[i], 0), i == (int)show_usd);
    }
    double lifetime;
    if (show_usd) {
        if (has_amount) {
            char amount[24];
            compact_usd(amount, sizeof amount, sum);
            text(tokens, amount);
        } else text(tokens, any_unpriced ? "Unpriced" : "N/A");
        text(usage_caption, any_unpriced ? "Known cost / 7d" : "API est. / 7d");
    } else {
        if (number(usage, "lifetime_tokens", &lifetime)) tokens_text(tokens, lifetime);
        else text(tokens, "N/A");
        text(usage_caption, "Lifetime tokens");
    }
    lv_point_t amount_size;
    lv_text_get_size(&amount_size, lv_label_get_text(tokens), &lv_font_montserrat_32, 0, 0, 800, LV_TEXT_FLAG_NONE);
    const lv_font_t *amount_font = amount_size.x > 118 ? &lv_font_montserrat_24 : &lv_font_montserrat_32;
    if (lv_obj_get_style_text_font(tokens, 0) != amount_font) lv_obj_set_style_text_font(tokens, amount_font, 0);
    if (selected >= 0) {
        const char *date = day_dates[selected] + 5;
        char amount[24];
        if (show_usd && amounts[selected] >= 0) {
            compact_usd(amount, sizeof amount, amounts[selected]);
            format(usage_day, "%s  %s%s", date, unpriced[selected] ? "Known " : "", amount);
        } else if (amounts[selected] >= 0) {
            compact_tokens(amount, sizeof amount, amounts[selected]);
            format(usage_day, "%s  %s", date, amount);
        } else format(usage_day, "%s  %s", date, unpriced[selected] ? "Unpriced" : "N/A");
    } else text(usage_day, "");

    for (int day = 0; day < 7; day++) {
        visible(day_options[day], day_dates[day][0] != '\0');
        text(day_labels[day], day_dates[day][0] ? day_dates[day] + 8 : "");
        control_selected(day_options[day], day_labels[day], day == selected);
        bool measured = amounts[day] >= 0;
        visible(days[day], measured);
        if (measured) {
            int height = 2 + (peak > 0 ? (int)(29 * amounts[day] / peak) : 0);
            if (lv_obj_get_height(days[day]) != height) {
                lv_obj_set_pos(days[day], 7, 32 - height);
                lv_obj_set_size(days[day], 24, height);
            }
            lv_color_t color = lv_color_hex(day == selected ? ACCENT : 0x4B716D);
            if (!lv_color_eq(lv_obj_get_style_bg_color(days[day], 0), color))
                lv_obj_set_style_bg_color(days[day], color, 0);
        }
    }
}

static void show_reset(lv_obj_t *target, const char *value, bool beijing)
{
    struct tm utc = {0};
    const char *zone = strptime(value, "%Y-%m-%dT%H:%M:%S", &utc);
    if (!zone || (strcmp(zone, "+00:00") && strcmp(zone, "Z")) || utc.tm_year <= 70) {
        text(target, "");
        return;
    }
    if (beijing) utc.tm_hour += 8;
    if (utc.tm_hour >= 24) {
        static const int days_in_month[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
        int year = utc.tm_year + 1900;
        bool leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
        int limit = days_in_month[utc.tm_mon] + (utc.tm_mon == 1 && leap);
        utc.tm_hour -= 24;
        if (++utc.tm_mday > limit) {
            utc.tm_mon = (utc.tm_mon + 1) % 12;
            utc.tm_mday = 1;
        }
    }
    format(target, "%02d-%02d %02d:%02d %s",
           utc.tm_mon + 1, utc.tm_mday, utc.tm_hour, utc.tm_min, beijing ? "UTC+8" : "UTC");
}

void status_view_connection(const char *message, bool online)
{
    visible(battery, online);
    text(connection, message);
    label_color(connection, online ? GREEN : AMBER);
}

static void render_music(const cJSON *music)
{
    const char *title = string(music, "title", "");
    const char *state = string(music, "playback_state", "");
    text(song, title);
    text(artist, *title ? string(music, "artist", "") : "");
    const bool known_rate = number(music, "playback_rate", &playback_rate);
    if (!known_rate) playback_rate = 0;
    const bool playing = *title && (!strcmp(state, "playing") || (known_rate && playback_rate > 0));
    const bool paused = *title && (!strcmp(state, "paused") || (known_rate && playback_rate == 0));
    text(song_state, !*title ? "No track" : playing ? "Playing" : paused ? "Paused" : "Syncing");
    label_color(song_state, playing ? GREEN : paused ? AMBER : MUTED);

    const bool has_duration = *title && number(music, "duration_seconds", &song_duration)
        && song_duration > 0 && song_duration < 86400;
    song_has_progress = has_duration && number(music, "elapsed_seconds", &song_elapsed) && song_elapsed >= 0;
    song_estimated = !strcmp(string(music, "position_source", ""), "estimated");
    visible(song_progress, has_duration);
    bar_color(song_progress, song_estimated ? BLUE : ACCENT);
    if (song_has_progress) {
        song_sample_tick = lv_tick_get();
        update_song_progress(NULL);
    } else {
        meter(song_progress, 0);
        if (has_duration) format(song_time, "--:-- / %d:%02d", (int)song_duration / 60, (int)song_duration % 60);
        else text(song_time, "");
    }
}

static void render_task_glow(const cJSON *module, const cJSON *claude)
{
    const char *activity = string(module, "activity_state", "");
    uint32_t tone = !strcmp(activity, "waiting") ? TASK_WAIT : !strcmp(activity, "running") ? TASK_RUN
        : !strcmp(activity, "finished") ? TASK_DONE : 0;
    const cJSON *item;
    cJSON_ArrayForEach(item, cJSON_GetObjectItemCaseSensitive(claude, "items")) {
        const char *state = string(item, "state", "");
        if (!strcmp(state, "waiting")) tone = TASK_WAIT;
        else if (tone != TASK_WAIT && !strcmp(state, "running")) tone = TASK_RUN;
    }
    lv_color_t glow = lv_color_hex(tone);
    visible(activity_chip, tone != 0);
    if (tone) {
        const char *name = tone == TASK_WAIT ? "!  Needs reply" : tone == TASK_RUN ? ">  Running" : "OK  Just finished";
        lv_color_t background = lv_color_hex(tone == TASK_WAIT ? 0x563818 : tone == TASK_RUN ? 0x193C50 : 0x432C54);
        if (!lv_color_eq(lv_obj_get_style_bg_color(activity_chip, 0), background))
            lv_obj_set_style_bg_color(activity_chip, background, 0);
        label_color(activity_caption, tone);
        text(activity_caption, name);
    }
    for (int index = 0; index < 4; index++) {
        lv_obj_t *strip = task_glow[index];
        if (tone && !lv_color_eq(lv_obj_get_style_bg_color(strip, 0), glow)) {
            lv_obj_set_style_bg_color(strip, glow, 0);
            lv_obj_set_style_bg_grad_color(strip, glow, 0);
        }
        visible(strip, tone != 0);
    }
}

static const char *task_state_label(const char *state)
{
    if (!strcmp(state, "waiting")) return "Needs reply";
    if (!strcmp(state, "running")) return "Running";
    if (!strcmp(state, "finished")) return "Done";
    if (!strcmp(state, "stopped")) return "Stopped";
    if (!strcmp(state, "open")) return "Open";
    if (!strcmp(state, "idle")) return "Idle";
    return "Process";
}

static void render_task_list(void)
{
    const char *modules[] = {"codex_tasks", "claude_tasks", "agy_tasks", "tasks"};
    const char *headings[] = {"Codex tasks", "Claude sessions", "AGY sessions", "Mac processes"};
    const cJSON *module = cJSON_GetObjectItemCaseSensitive(current_snapshot, modules[task_view]);
    text(task_heading, headings[task_view]);
    for (int i = 0; i < TASK_VIEW_COUNT; i++) {
        control_selected(view_options[i], lv_obj_get_child(view_options[i], 0), i == task_view);
    }
    const cJSON *active = cJSON_GetObjectItemCaseSensitive(module, "items");
    const cJSON *recent = task_view == CODEX ? cJSON_GetObjectItemCaseSensitive(module, "recent_items") : NULL;
    const int active_rows = cJSON_GetArraySize(active);
    double count, waiting;
    if (task_view == CODEX && number(module, "count", &count) && number(module, "waiting_count", &waiting)) {
        format(task_count, "%.0f running / %.0f waiting", count - waiting, waiting);
        label_color(task_count, waiting > 0 ? AMBER : count > 0 ? GREEN : MUTED);
    } else {
        label_color(task_count, MUTED);
        if (task_view != CODEX && number(module, "count", &count)) format(task_count, "%.0f sessions", count);
        else text(task_count, "");
    }

    for (int row = 0; row < 6; row++) {
        const cJSON *item = row < active_rows ? cJSON_GetArrayItem(active, row)
            : cJSON_GetArrayItem(recent, row - active_rows);
        if (!item) {
            visible(waiting_rows[row], false);
            visible(task_dots[row], false);
            text(task_states[row], "");
            text(task_times[row], "");
            const bool available = !strcmp(string(module, "status", ""), "ok");
            label_color(task_titles[row], MUTED);
            text(task_titles[row], row == 0 ? (available ? "No tasks" : module ? "Unavailable" : "Syncing") : "");
            continue;
        }
        const char *state = string(item, "state", task_view == CODEX ? "running" : "process");
        const bool running = !strcmp(state, "running");
        const bool needs_reply = !strcmp(state, "waiting");
        visible(waiting_rows[row], needs_reply);
        const bool ended = !strcmp(state, "finished") || !strcmp(state, "stopped");
        double cpu_percent;
        uint32_t color = needs_reply ? TASK_WAIT : running ? TASK_RUN : ended ? TASK_DONE : MUTED;
        if (task_view == MAC) {
            if (number(item, "cpu_percent", &cpu_percent)) format(task_states[row], "%.0f%% CPU", cpu_percent);
            else text(task_states[row], "-- CPU");
        } else text(task_states[row], task_state_label(state));
        label_color(task_states[row], color);
        visible(task_dots[row], true);
        if (!lv_color_eq(lv_obj_get_style_bg_color(task_dots[row], 0), lv_color_hex(color)))
            lv_obj_set_style_bg_color(task_dots[row], lv_color_hex(color), 0);
        text(task_titles[row], string(item, task_view == MAC ? "command" : "title", ""));
        label_color(task_titles[row], ended ? MUTED : INK);
        double seconds;
        const char *duration = task_view == MAC ? "runtime_seconds" : ended ? "finished_ago_seconds" : "elapsed_seconds";
        if (number(item, duration, &seconds)) {
            if (ended && seconds >= 60) format(task_times[row], "%dm ago", (int)seconds / 60);
            else if (ended) format(task_times[row], "%ds ago", (int)seconds);
            else if (seconds >= 3600) format(task_times[row], "%dh %02dm", (int)seconds / 3600, (int)seconds / 60 % 60);
            else if (seconds >= 60) format(task_times[row], "%dm", (int)seconds / 60);
            else format(task_times[row], "%ds", (int)seconds);
        } else text(task_times[row], "");
    }
}

static void render_agents(const cJSON *snapshot)
{
    const cJSON *quota = cJSON_GetObjectItemCaseSensitive(snapshot, "claude");
    const bool stale = !strcmp(string(quota, "status", ""), "stale");
    text(claude_source, stale ? "Parallels / Last sample" : "Parallels");
    text(home_claude_sample, stale ? "Last sample" : "");
    const char *windows[] = {"five_hour", "weekly"};
    const char *modules[] = {"claude_tasks", "agy_tasks"};
    for (int i = 0; i < 2; i++) {
        const cJSON *window = cJSON_GetObjectItemCaseSensitive(quota, windows[i]);
        double remaining;
        bool measured = number(window, "remaining_percent", &remaining);
        visible(claude_meters[i], measured);
        if (i == 1) visible(home_claude_meter, measured);
        if (measured) {
            const double used = 100 - remaining;
            format(claude_values[i], "%.1f%%", used);
            format(home_claude_values[i], "%.1f%%", used);
            label_color(claude_values[i], quota_color(remaining));
            label_color(home_claude_values[i], quota_color(remaining));
            bar_color(claude_meters[i], quota_color(remaining));
            meter(claude_meters[i], (int)(used + 0.5));
            if (i == 1) {
                bar_color(home_claude_meter, quota_color(remaining));
                meter(home_claude_meter, (int)(used + 0.5));
            }
        } else {
            text(claude_values[i], "N/A");
            text(home_claude_values[i], "N/A");
            label_color(claude_values[i], MUTED);
            label_color(home_claude_values[i], MUTED);
        }
        const char *pacific_reset = string(window, "reset_at_pacific", "");
        if (*pacific_reset) text(claude_resets[i], pacific_reset);
        else show_reset(claude_resets[i], string(window, "reset_at", ""), false);
        const cJSON *usage = cJSON_GetObjectItemCaseSensitive(snapshot, i ? "agy_tokens" : "claude_tokens");
        render_local_tokens(usage, agent_tokens[i], agent_token_caption[i], agent_cost[i]);

        const cJSON *sessions = cJSON_GetObjectItemCaseSensitive(snapshot, modules[i]);
        const cJSON *rows = cJSON_GetObjectItemCaseSensitive(sessions, "items");
        double count = 0;
        if (number(sessions, "count", &count)) format(agent_count[i], "%.0f", count);
        else text(agent_count[i], "");
        for (int row = 0; row < 5; row++) {
            const cJSON *task = cJSON_GetArrayItem(rows, row);
            if (!task) {
                visible(agent_waiting[i][row], false);
                text(agent_states[i][row], "");
                const char *empty = !strcmp(string(sessions, "status", ""), "ok") ?
                    (count > 0 ? "List unavailable" : "No sessions") : "Unavailable";
                text(agent_titles[i][row], row == 0 ? empty : "");
                continue;
            }
            const char *state = string(task, "state", "");
            bool running = !strcmp(state, "running");
            bool waiting = !strcmp(state, "waiting");
            visible(agent_waiting[i][row], waiting);
            text(agent_states[i][row], task_state_label(state));
            label_color(agent_states[i][row], running ? TASK_RUN : waiting ? TASK_WAIT : MUTED);
            text(agent_titles[i][row], string(task, "title", ""));
        }
    }
}

static void render_details(const cJSON *snapshot)
{
    const cJSON *system = cJSON_GetObjectItemCaseSensitive(snapshot, "system");
    double percent, used, free, total;
    bool has_disk = number(system, "disk_percent", &percent) && number(system, "disk_used_gb", &used)
        && number(system, "disk_free_gb", &free) && number(system, "disk_total_gb", &total);
    visible(disk_bar, has_disk);
    if (has_disk) {
        format(disk_percent, "%.0f%%", percent);
        meter(disk_bar, (int)(percent + 0.5));
        format(disk_used, "%.0f / %.0f GB used", used, total);
        format(disk_free, "%.0f GB free", free);
    } else {
        text(disk_percent, "N/A");
        text(disk_used, "");
        text(disk_free, "");
    }

    const cJSON *antigravity = cJSON_GetObjectItemCaseSensitive(snapshot, "antigravity");
    const cJSON *items = cJSON_GetObjectItemCaseSensitive(antigravity, "items");
    bool has_source = !strcmp(string(antigravity, "source", ""), "codexbar");
    bool account_scoped = cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(antigravity, "account_scoped"));
    text(quota_source, !has_source ? "" : account_scoped ? "CodexBar account" : "CodexBar Local / CLI");
    for (int row = 0; row < 6; row++) {
        const cJSON *item = cJSON_GetArrayItem(items, row);
        double remaining;
        bool measured = number(item, "remaining_percent", &remaining);
        // The collector emits the four standard windows before optional extras.
        if (row < 4) {
            if (measured) format(home_agy_values[row], "%.0f%%", remaining);
            else text(home_agy_values[row], "N/A");
            label_color(home_agy_values[row], measured ? quota_color(remaining) : MUTED);
        }
        text(quota_names[row], string(item, "title", row == 0 ? "Unavailable" : ""));
        visible(quota_bars[row], measured);
        if (measured) {
            format(quota_values[row], "%.2f%%", remaining);
            meter(quota_bars[row], (int)(remaining + 0.5));
            bar_color(quota_bars[row], quota_color(remaining));
        } else text(quota_values[row], item ? "N/A" : "");
        show_reset(quota_resets[row], string(item, "reset_at", ""), true);
    }

    const cJSON *cost_module = cJSON_GetObjectItemCaseSensitive(snapshot, "codex_cost");
    items = cJSON_GetObjectItemCaseSensitive(cost_module, "daily");
    for (int row = 0; row < 7; row++) {
        const cJSON *item = cJSON_GetArrayItem(items, row);
        double tokens, usd, unpriced;
        char amount[24];
        const char *date = string(item, "date", "");
        text(cost_date[row], strlen(date) == 10 ? date + 5 : "");
        if (!number(item, "tokens", &tokens) || !number(item, "usd", &usd)) {
            text(cost_tokens[row], row == 0 ? "--" : "");
            text(cost_usd[row], "");
        } else if (number(item, "unpriced_requests", &unpriced) && unpriced > 0) {
            tokens_text(cost_tokens[row], tokens);
            compact_usd(amount, sizeof amount, usd);
            if (usd > 0) format(cost_usd[row], "Known %s", amount);
            else text(cost_usd[row], "Unpriced");
            label_color(cost_usd[row], AMBER);
        } else {
            tokens_text(cost_tokens[row], tokens);
            compact_usd(amount, sizeof amount, usd);
            text(cost_usd[row], amount);
            label_color(cost_usd[row], INK);
        }
    }

    const cJSON *task_module = cJSON_GetObjectItemCaseSensitive(snapshot, "tasks");
    items = cJSON_GetObjectItemCaseSensitive(task_module, "items");
    for (int row = 0; row < 6; row++) {
        const cJSON *item = cJSON_GetArrayItem(items, row);
        const char *command = string(item, "command", "");
        double cpu;
        if (!item && row == 0)
            command = !strcmp(string(task_module, "status", ""), "ok") ? "No processes" : "Unavailable";
        text(processes[row], command);
        if (number(item, "cpu_percent", &cpu)) format(process_cpu[row], "%.0f%%", cpu);
        else text(process_cpu[row], "");
    }
}

void status_view_render(cJSON *snapshot)
{
    cJSON_Delete(current_snapshot);
    current_snapshot = snapshot;
    const cJSON *codex = cJSON_GetObjectItemCaseSensitive(snapshot, "codex");
    const cJSON *week = cJSON_GetObjectItemCaseSensitive(codex, "weekly");
    const cJSON *deepseek = cJSON_GetObjectItemCaseSensitive(snapshot, "deepseek");
    const cJSON *system = cJSON_GetObjectItemCaseSensitive(snapshot, "system");
    const cJSON *clocks = cJSON_GetObjectItemCaseSensitive(system, "clocks");
    const char *clock_keys[] = {"pacific", "utc_plus_8"};
    const char *date_keys[] = {"pacific_date", "utc_plus_8_date"};
    const char *clock_zones[] = {string(clocks, "pacific_zone", "PT"), "UTC+8"};
    for (int i = 0; i < 2; i++) {
        format(clock_values[i], "%.5s", string(clocks, clock_keys[i], "--:--"));
        const char *date = string(clocks, date_keys[i], "");
        if (strlen(date) == 10) format(clock_captions[i], "%s  %.5s", clock_zones[i], date + 5);
        else text(clock_captions[i], clock_zones[i]);
    }
    const cJSON *music = cJSON_GetObjectItemCaseSensitive(snapshot, "music");
    double value;

    const bool has_week = number(week, "remaining_percent", &value);
    if (has_week) {
        format(weekly, "%.0f%%", value);
        uint32_t tone = quota_color(value);
        label_color(weekly, tone);
        bar_color(quota_meter, tone);
        meter(quota_meter, (int)value);
    } else {
        text(weekly, "--");
        label_color(weekly, MUTED);
    }
    visible(quota_meter, has_week);
    show_reset(reset_at, string(week, "reset_at", ""), true);

    render_usage();
    render_local_tokens(cJSON_GetObjectItemCaseSensitive(snapshot, "claude_tokens"), claude_tokens, claude_token_caption, claude_cost_usd);
    render_local_tokens(cJSON_GetObjectItemCaseSensitive(snapshot, "agy_tokens"), agy_tokens, agy_token_caption, agy_cost_usd);
    if (number(deepseek, "total_balance", &value)) {
        const char *currency = string(deepseek, "currency", "");
        format(balance, "%.2f", value);
        text(balance_currency, currency);
        label_color(balance, !strcmp(currency, "CNY") && value < 10 ? RED : INK);
    } else {
        text(balance, "--");
        text(balance_currency, "");
        label_color(balance, MUTED);
    }

    if (number(system, "battery_percent", &value)) format(battery, "Battery %.0f%%", value);
    else text(battery, "");
    bool available = number(system, "cpu_percent", &value);
    visible(cpu_meter, available);
    if (available) {
        format(cpu, "%.0f%%", value);
        meter(cpu_meter, (int)(value + 0.5));
    } else text(cpu, "--");
    available = number(system, "memory_percent", &value);
    visible(memory_meter, available);
    if (available) {
        format(memory, "%.0f%%", value);
        meter(memory_meter, (int)(value + 0.5));
    } else text(memory, "--");
    double used, total;
    if (number(system, "memory_used_gb", &used) && number(system, "memory_total_gb", &total)) {
        format(memory_gb, "%.1f/%.1f GB", used, total);
    } else text(memory_gb, "");
    char upload[18], download[18];
    rate(upload, sizeof upload, system, "upload_bytes_per_second");
    rate(download, sizeof download, system, "download_bytes_per_second");
    format(network, "%s / %s B/s", upload, download);

    render_task_glow(cJSON_GetObjectItemCaseSensitive(snapshot, "codex_tasks"),
                     cJSON_GetObjectItemCaseSensitive(snapshot, "claude_tasks"));
    render_task_list();
    render_agents(snapshot);
    render_music(music);
    render_details(snapshot);
}
