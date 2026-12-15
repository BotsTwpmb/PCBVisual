idf_component_register(
    SRCS "main.c" "status_view.c" "status_ble.c" "fonts/pcbv_font_cjk_18.c" "../vendor/waveshare_rgb_lcd_port.c"
    INCLUDE_DIRS "." "../vendor"
    PRIV_REQUIRES esp_driver_gpio esp_driver_i2c esp_lcd esp_hw_support json nvs_flash bt
)
