#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "esp_log.h"
#include "esp_random.h"
#include "esp_lv_adapter.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

#include "status_ble.h"
#include "status_view.h"

static const char *TAG = "pcbv_ble";
static const char NAME[] = "PCBvisual";
static QueueHandle_t snapshots;
static status_packet_t incoming;
static uint8_t own_address;

static const ble_uuid128_t SERVICE = BLE_UUID128_INIT(
    0x96, 0x6e, 0x13, 0xf2, 0x29, 0xea, 0x51, 0xab,
    0x1e, 0x4c, 0x67, 0x4f, 0x9d, 0x28, 0x05, 0x8a);
static const ble_uuid128_t DATA = BLE_UUID128_INIT(
    0x96, 0x6e, 0x13, 0xf2, 0x29, 0xea, 0x51, 0xab,
    0x1e, 0x4c, 0x67, 0x4f, 0x9e, 0x28, 0x05, 0x8a);

void ble_store_config_init(void);
static int gap_event(struct ble_gap_event *event, void *unused);

static void show(const char *text)
{
    if (esp_lv_adapter_lock(500) == ESP_OK) {
        status_view_connection(text, false);
        esp_lv_adapter_unlock();
    }
}

static int receive_chunk(uint16_t connection, uint16_t attribute, struct ble_gatt_access_ctxt *ctx, void *unused)
{
    (void)attribute;
    (void)unused;
    struct ble_gap_conn_desc peer;
    if (ble_gap_conn_find(connection, &peer) || !peer.sec_state.encrypted || !peer.sec_state.authenticated) {
        return BLE_ATT_ERR_INSUFFICIENT_AUTHEN;
    }

    // Offset (little endian), final flag, then the bytes of this JSON frame.
    uint8_t packet[243];
    uint16_t length = OS_MBUF_PKTLEN(ctx->om);
    if (length < 4 || length > sizeof packet) return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
    if (os_mbuf_copydata(ctx->om, 0, length, packet)) return BLE_ATT_ERR_UNLIKELY;

    size_t offset = packet[0] | ((size_t)packet[1] << 8);
    size_t size = length - 3;
    if (offset == 0) incoming.length = 0;
    if (offset != incoming.length || size >= sizeof incoming.data - incoming.length || packet[2] > 1) {
        incoming.length = 0;
        return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
    }
    memcpy(incoming.data + offset, packet + 3, size);
    incoming.length += size;
    if (packet[2] == 1) {
        incoming.data[incoming.length] = 0;
        xQueueOverwrite(snapshots, &incoming);
        incoming.length = 0;
    }
    return 0;
}

static const struct ble_gatt_chr_def characteristics[] = {
    {.uuid = &DATA.u, .access_cb = receive_chunk,
     .flags = BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_WRITE_ENC | BLE_GATT_CHR_F_WRITE_AUTHEN},
    {0},
};
static const struct ble_gatt_svc_def services[] = {
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = &SERVICE.u, .characteristics = characteristics},
    {0},
};

static void advertise(void)
{
    struct ble_hs_adv_fields fields = {
        .flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP,
        .uuids128 = &SERVICE,
        .num_uuids128 = 1,
        .uuids128_is_complete = 1,
    };
    struct ble_hs_adv_fields response = {
        .name = (const uint8_t *)NAME,
        .name_len = sizeof NAME - 1,
        .name_is_complete = 1,
    };
    struct ble_gap_adv_params parameters = {
        .conn_mode = BLE_GAP_CONN_MODE_UND, .disc_mode = BLE_GAP_DISC_MODE_GEN,
    };
    int error = ble_gap_adv_set_fields(&fields);
    if (!error) error = ble_gap_adv_rsp_set_fields(&response);
    if (!error) error = ble_gap_adv_start(own_address, NULL, BLE_HS_FOREVER, &parameters, gap_event, NULL);
    if (error) ESP_LOGE(TAG, "Advertising failed: %d", error);
    else ESP_LOGI(TAG, "Advertising");
}

static int gap_event(struct ble_gap_event *event, void *unused)
{
    (void)unused;
    switch (event->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (event->connect.status) advertise();
        else {
            incoming.length = 0;
            int error = ble_gap_security_initiate(event->connect.conn_handle);
            if (error) ESP_LOGW(TAG, "Pairing start status: %d", error);
        }
        break;
    case BLE_GAP_EVENT_DISCONNECT:
        incoming.length = 0;
        xQueueReset(snapshots);
        show("Bluetooth");
        advertise();
        break;
    case BLE_GAP_EVENT_ENC_CHANGE:
        if (!event->enc_change.status) {
            show("Waiting for Mac");
            ESP_LOGI(TAG, "Encrypted connection established");
        } else ESP_LOGW(TAG, "Pairing failed: %d", event->enc_change.status);
        break;
    case BLE_GAP_EVENT_PASSKEY_ACTION:
        if (event->passkey.params.action == BLE_SM_IOACT_DISP) {
            struct ble_sm_io input = {.action = BLE_SM_IOACT_DISP, .passkey = esp_random() % 1000000};
            char notice[24];
            snprintf(notice, sizeof notice, "Pair %06" PRIu32, input.passkey);
            show(notice);
            int error = ble_sm_inject_io(event->passkey.conn_handle, &input);
            if (error) ESP_LOGW(TAG, "Pairing code status: %d", error);
        }
        break;
    case BLE_GAP_EVENT_REPEAT_PAIRING:
        return BLE_GAP_REPEAT_PAIRING_IGNORE;
    default:
        break;
    }
    return 0;
}

static void sync_host(void)
{
    int error = ble_hs_util_ensure_addr(0);
    if (!error) error = ble_hs_id_infer_auto(0, &own_address);
    if (error) ESP_LOGE(TAG, "Cannot establish Bluetooth identity: %d", error);
    else advertise();
}

static void run_host(void *unused)
{
    (void)unused;
    nimble_port_run();
    nimble_port_freertos_deinit();
}

esp_err_t status_ble_init(QueueHandle_t queue)
{
    snapshots = queue;
    esp_err_t error = nimble_port_init();
    if (error != ESP_OK) return error;
    ble_hs_cfg.sync_cb = sync_host;
    ble_hs_cfg.sm_io_cap = BLE_HS_IO_DISPLAY_ONLY;
    ble_hs_cfg.sm_bonding = 1;
    ble_hs_cfg.sm_mitm = 1;
    ble_hs_cfg.sm_sc = 1;
    ble_hs_cfg.sm_our_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
    ble_hs_cfg.sm_their_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
    ble_svc_gap_init();
    ble_svc_gatt_init();
    if (ble_svc_gap_device_name_set(NAME) || ble_gatts_count_cfg(services) || ble_gatts_add_svcs(services)) {
        return ESP_FAIL;
    }
    ble_store_config_init();
    nimble_port_freertos_init(run_host);
    return ESP_OK;
}
