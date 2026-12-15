#import <AppKit/AppKit.h>
#import <CoreBluetooth/CoreBluetooth.h>
#import <Foundation/Foundation.h>

@interface StatusBridge : NSObject <CBCentralManagerDelegate, CBPeripheralDelegate>
@end

@implementation StatusBridge {
    CBCentralManager *_central;
    CBPeripheral *_device;
    CBCharacteristic *_destination;
    CBUUID *_serviceID;
    CBUUID *_statusID;
    NSURLSession *_client;
    NSTimer *_timer;
    NSData *_snapshot;
    NSUInteger _offset;
    NSUInteger _generation;
    BOOL _fetching;
    BOOL _reportedSuccess;
}

static void logStatus(NSString *message) {
    fputs(message.UTF8String, stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

- (instancetype)init {
    self = [super init];
    if (!self) return nil;
    _serviceID = [CBUUID UUIDWithString:@"8A05289D-4F67-4C1E-AB51-EA29F2136E96"];
    _statusID = [CBUUID UUIDWithString:@"8A05289E-4F67-4C1E-AB51-EA29F2136E96"];
    NSURLSessionConfiguration *config = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    config.timeoutIntervalForRequest = 3;
    config.connectionProxyDictionary = @{};
    _client = [NSURLSession sessionWithConfiguration:config];
    _central = [[CBCentralManager alloc] initWithDelegate:self queue:dispatch_get_main_queue()];
    __weak StatusBridge *bridge = self;
    _timer = [NSTimer scheduledTimerWithTimeInterval:2 repeats:YES block:^(NSTimer *unused) {
        [bridge refresh];
    }];
    return self;
}

- (void)scan {
    if (_central.state != CBManagerStatePoweredOn || _device) return;
    [_central scanForPeripheralsWithServices:@[_serviceID] options:nil];
    logStatus(@"Waiting for the PCBvisual display.");
}

- (void)centralManagerDidUpdateState:(CBCentralManager *)central {
    switch (central.state) {
    case CBManagerStatePoweredOn: [self scan]; break;
    case CBManagerStateUnauthorized: logStatus(@"Bluetooth permission is required for PCBvisual Bridge."); break;
    case CBManagerStatePoweredOff: logStatus(@"Bluetooth is off."); break;
    case CBManagerStateUnsupported: logStatus(@"Bluetooth LE is unavailable."); break;
    default: break;
    }
}

- (void)centralManager:(CBCentralManager *)central didDiscoverPeripheral:(CBPeripheral *)device
     advertisementData:(NSDictionary<NSString *, id> *)data RSSI:(NSNumber *)rssi {
    if (_device) return;
    [central stopScan];
    _device = device;
    device.delegate = self;
    [central connectPeripheral:device options:nil];
    logStatus(@"Discovered PCBvisual.");
}

- (void)centralManager:(CBCentralManager *)central didConnectPeripheral:(CBPeripheral *)device {
    [device discoverServices:@[_serviceID]];
    logStatus(@"Bluetooth link connected. Enter the display code if macOS asks.");
}

- (void)resetConnection {
    _generation++;
    _device = nil;
    _destination = nil;
    _snapshot = nil;
    _fetching = NO;
    _reportedSuccess = NO;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        [self scan];
    });
}

- (void)centralManager:(CBCentralManager *)central didFailToConnectPeripheral:(CBPeripheral *)device error:(NSError *)error {
    logStatus(@"The display did not connect.");
    [self resetConnection];
}

- (void)centralManager:(CBCentralManager *)central didDisconnectPeripheral:(CBPeripheral *)device error:(NSError *)error {
    logStatus(@"The display disconnected.");
    [self resetConnection];
}

- (void)peripheral:(CBPeripheral *)device didDiscoverServices:(NSError *)error {
    if (!error) {
        for (CBService *service in device.services) {
            if ([service.UUID isEqual:_serviceID]) {
                [device discoverCharacteristics:@[_statusID] forService:service];
                return;
            }
        }
    }
    [_central cancelPeripheralConnection:device];
}

- (void)peripheral:(CBPeripheral *)device didDiscoverCharacteristicsForService:(CBService *)service error:(NSError *)error {
    if (!error) {
        for (CBCharacteristic *characteristic in service.characteristics) {
            if ([characteristic.UUID isEqual:_statusID] && (characteristic.properties & CBCharacteristicPropertyWrite)) {
                _destination = characteristic;
                [self refresh];
                return;
            }
        }
    }
    [_central cancelPeripheralConnection:device];
}

- (void)refresh {
    if (!_destination || _fetching || _snapshot) return;
    _fetching = YES;
    NSUInteger generation = _generation;
    NSURL *url = [NSURL URLWithString:@"http://127.0.0.1:8765/api/status"];
    [ [_client dataTaskWithURL:url completionHandler:^(NSData *data, NSURLResponse *reply, NSError *error) {
        NSData *result = nil;
        if (data.length && [(NSHTTPURLResponse *)reply statusCode] == 200) {
            id decoded = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
            if ([decoded isKindOfClass:[NSDictionary class]] &&
                [decoded[@"schema_version"] isEqual:@1]) {
                NSMutableDictionary *fields = [NSMutableDictionary dictionary];
                for (NSString *key in @[@"schema_version", @"codex", @"deepseek", @"system", @"tasks", @"music",
                                        @"codex_tasks", @"antigravity", @"claude"]) {
                    fields[key] = decoded[key];
                }
                for (NSString *key in @[@"claude_tokens", @"agy_tokens"]) {
                    NSDictionary *usage = decoded[key];
                    if (![usage isKindOfClass:[NSDictionary class]] || ![usage[@"status"] isEqual:@"ok"] ||
                        ![usage[@"total_tokens"] isKindOfClass:[NSNumber class]]) continue;
                    NSMutableDictionary *compact = [@{@"total_tokens": usage[@"total_tokens"],
                        @"partial": @([usage[@"partial"] isEqual:@YES])} mutableCopy];
                    if ([usage[@"usd"] isKindOfClass:[NSNumber class]]) {
                        compact[@"usd"] = usage[@"usd"];
                        compact[@"cost_partial"] = @([usage[@"cost_partial"] isEqual:@YES]);
                    }
                    fields[key] = compact;
                }
                for (NSString *key in @[@"claude_tasks", @"agy_tasks"]) {
                    NSDictionary *module = decoded[key];
                    if (![module isKindOfClass:[NSDictionary class]]) continue;
                    NSMutableArray *rows = [NSMutableArray array];
                    NSArray *items = module[@"items"];
                    if (![items isKindOfClass:[NSArray class]]) continue;
                    for (NSDictionary *task in items) {
                        if (rows.count == 5) break;
                        if (![task isKindOfClass:[NSDictionary class]] || !task[@"title"] || !task[@"state"]) continue;
                        [rows addObject:@{@"title": task[@"title"], @"state": task[@"state"]}];
                    }
                    fields[key] = @{@"items": rows, @"count": module[@"count"] ?: [NSNull null],
                                    @"status": module[@"status"] ?: @"unavailable"};
                }
                NSDictionary *cost = decoded[@"codex_cost"];
                NSArray *daily = cost[@"daily"];
                if ([daily isKindOfClass:[NSArray class]]) {
                    NSUInteger count = MIN(daily.count, 7);
                    fields[@"codex_cost"] = @{
                        @"daily": [daily subarrayWithRange:NSMakeRange(daily.count - count, count)]
                    };
                }
                result = [NSJSONSerialization dataWithJSONObject:fields options:0 error:nil];
                if (result.length >= 8192) {
                    for (NSString *key in @[@"claude_tasks", @"agy_tasks"]) {
                        NSMutableDictionary *module = [fields[key] mutableCopy];
                        module[@"items"] = @[];
                        fields[key] = module;
                    }
                    result = [NSJSONSerialization dataWithJSONObject:fields options:0 error:nil];
                }
            }
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self->_generation != generation) return;
            self->_fetching = NO;
            if (!result.length || result.length >= 8192 || !self->_destination) return;
            self->_snapshot = result;
            self->_offset = 0;
            [self transmit];
        });
    }] resume];
}

- (void)transmit {
    NSUInteger maxWrite = [_device maximumWriteValueLengthForType:CBCharacteristicWriteWithResponse];
    if (maxWrite <= 3) {
        _snapshot = nil;
        return;
    }
    NSUInteger bytes = MIN(_snapshot.length - _offset, MIN(240, maxWrite - 3));
    const uint8_t header[] = {_offset & 255, _offset >> 8, _offset + bytes == _snapshot.length};
    NSMutableData *packet = [NSMutableData dataWithBytes:header length:sizeof header];
    [packet appendBytes:(const uint8_t *)_snapshot.bytes + _offset length:bytes];
    _offset += bytes;
    [_device writeValue:packet forCharacteristic:_destination type:CBCharacteristicWriteWithResponse];
}

- (void)peripheral:(CBPeripheral *)device didWriteValueForCharacteristic:(CBCharacteristic *)characteristic error:(NSError *)error {
    if (![characteristic.UUID isEqual:_statusID] || !_snapshot) return;
    if (error) {
        logStatus([NSString stringWithFormat:@"Bluetooth write waiting or failed (%ld).", (long)error.code]);
        _snapshot = nil;
    } else if (_offset < _snapshot.length) {
        [self transmit];
    } else {
        _snapshot = nil;
        if (!_reportedSuccess) {
            logStatus(@"Live Mac snapshot sent.");
            _reportedSuccess = YES;
        }
    }
}
@end

int main(void) {
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        __attribute__((objc_precise_lifetime)) StatusBridge *bridge = [StatusBridge new];
        if (!bridge) return 1;
        [app run];
    }
    return 0;
}
