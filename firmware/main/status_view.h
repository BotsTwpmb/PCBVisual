#pragma once

#include <stdbool.h>

#include "cJSON.h"

void status_view_init(void);
void status_view_connection(const char *message, bool online);
// Transfers ownership of the latest snapshot to the view. Call with LVGL locked.
void status_view_render(cJSON *snapshot);
