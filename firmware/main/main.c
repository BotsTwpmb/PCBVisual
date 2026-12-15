#include <stdbool.h>

#include "cJSON.h"
#include "esp_check.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "nvs_flash.h"

#include "status_ble.h"
#include "status_view.h"
#include "waveshare_rgb_lcd_port.h"

static void start_display(void)
{
    const esp_lv_adapter_rotation_t rotation = ESP_LV_ADAPTER_ROTATE_0;
    const esp_lv_adapter_tear_avoid_mode_t tear = ESP_LV_ADAPTER_TEAR_AVOID_MODE_DOUBLE_DIRECT;
    const uint8_t frames = esp_lv_adapter_get_required_frame_buffer_count(tear, rotation);
    esp_lcd_panel_handle_t lcd = NULL;
    esp_lcd_touch_handle_t touch = NULL;
    ESP_ERROR_CHECK(waveshare_esp32_s3_rgb_lcd_init(frames, &lcd, &touch));
    ESP_ERROR_CHECK(waveshare_rgb_lcd_backlight_on());

    esp_lv_adapter_config_t adapter = ESP_LV_ADAPTER_DEFAULT_CONFIG();
    adapter.task_stack_size = 12 * 1024;
    adapter.stack_in_psram = true;
    ESP_ERROR_CHECK(esp_lv_adapter_init(&adapter));
    // Keep additional widget memory in PSRAM. LVGL caps each pool at 64 KiB here.
    const size_t ui_pool_size = 64 * 1024;
    for (int i = 0; i < 2; i++) {
        void *ui_pool = heap_caps_malloc(ui_pool_size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        ESP_ERROR_CHECK(ui_pool && lv_mem_add_pool(ui_pool, ui_pool_size) ? ESP_OK : ESP_ERR_NO_MEM);
    }
    esp_lv_adapter_display_config_t display = ESP_LV_ADAPTER_DISPLAY_RGB_DEFAULT_CONFIG(
        lcd, NULL, EXAMPLE_LCD_H_RES, EXAMPLE_LCD_V_RES, rotation
    );
    display.tear_avoid_mode = tear;
    display.profile.use_psram = true;
    lv_display_t *device = esp_lv_adapter_register_display(&display);
    ESP_ERROR_CHECK(device ? ESP_OK : ESP_ERR_NO_MEM);
    if (touch) {
        esp_lv_adapter_touch_config_t input = ESP_LV_ADAPTER_TOUCH_DEFAULT_CONFIG(device, touch);
        lv_indev_t *pointer = esp_lv_adapter_register_touch(&input);
        ESP_ERROR_CHECK(pointer ? ESP_OK : ESP_ERR_NO_MEM);
    }
    ESP_ERROR_CHECK(esp_lv_adapter_start());
    ESP_ERROR_CHECK(esp_lv_adapter_lock(-1));
    status_view_init();
    lv_mem_monitor_t ui_memory;
    lv_mem_monitor(&ui_memory);
    ESP_LOGI("pcbv", "LVGL memory free after layout: %u bytes", (unsigned)ui_memory.free_size);
    esp_lv_adapter_unlock();
}

void app_main(void)
{
    ESP_ERROR_CHECK(nvs_flash_init());
    start_display();
    QueueHandle_t snapshots = xQueueCreate(1, sizeof(status_packet_t));
    ESP_ERROR_CHECK(snapshots ? status_ble_init(snapshots) : ESP_ERR_NO_MEM);

    static status_packet_t packet;
    bool online = false;
    unsigned received = 0;
    while (true) {
        if (xQueueReceive(snapshots, &packet, pdMS_TO_TICKS(8000)) == pdTRUE) {
            cJSON *data = cJSON_ParseWithLengthOpts(packet.data, packet.length + 1, NULL, true);
            const cJSON *schema = cJSON_GetObjectItemCaseSensitive(data, "schema_version");
            if (cJSON_IsNumber(schema) && schema->valuedouble == 1 && esp_lv_adapter_lock(500) == ESP_OK) {
                status_view_render(data);
                data = NULL;
                status_view_connection("Online", true);
                esp_lv_adapter_unlock();
                if (!online) ESP_LOGI("pcbv", "Real Mac snapshot displayed");
                online = true;
                if (received < 10 && ++received == 10) ESP_LOGI("pcbv", "Ten consecutive snapshots displayed");
            }
            cJSON_Delete(data);
        } else if (online && esp_lv_adapter_lock(500) == ESP_OK) {
            status_view_render(NULL);
            status_view_connection("Bluetooth", false);
            esp_lv_adapter_unlock();
            ESP_LOGI("pcbv", "Snapshot timeout; readings cleared");
            online = false;
            received = 0;
        }
    }
}
