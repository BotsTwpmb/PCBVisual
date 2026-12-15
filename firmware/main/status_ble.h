#pragma once

#include <stddef.h>

#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"

typedef struct {
    size_t length;
    char data[8192];
} status_packet_t;

esp_err_t status_ble_init(QueueHandle_t snapshots);
