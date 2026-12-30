# 07-slow-release — k3s

Thời gian bắt đầu 2026-12-30T19:35:47+07:00.

Isolation Forest v2 dùng 9 chỉ số, ngưỡng 0,454153, trung bình tối đa 12 mẫu. Hai lần vượt ngưỡng liên tiếp kích hoạt POST /api/alerts. Chu kỳ 30 giây, gửi lại sau 120 giây. Hiệu chỉnh trên 7 mẫu cách 10 giây, điền 0 cho dữ liệu thiếu. Tải tuần tự 3 req/s, tỷ lệ menu/health/order 5:3:2. Ca 09 chạy hai luồng với mục tiêu 40 req/s mỗi luồng. Ca 08 tạm dừng Redis 150 giây. Không duyệt đề xuất sửa.

Gây lỗi: 2026-12-30T19:38:02+07:00. Phục hồi: 2026-12-30T19:40:49+07:00.
Log lỗi Redis: 8}. Số request theo mục tiêu tải/mã HTTP: {'3/200': 463, '3/504': 1, '3/502': 8}.

| Giờ | Giai đoạn | req/s | TB (s) | Redis | 5xx/s | RAM MiB | CPU | Điểm gốc | Điểm TB | Liên tiếp | Chỉ số lệch nhất | Alert |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 19:37:02 | normal | 3.37793 | 0.00150 | 1.00000 | — | 107.16797 | 0.00445 | 0.38157 | 0.38157 | 0 |  |  |
| 19:37:32 | normal | 3.24452 | 0.00151 | 1.00000 | — | 106.97266 | 0.00532 | 0.38412 | 0.38284 | 0 |  |  |
| 19:38:02 | normal | 3.20007 | 0.00147 | 1.00000 | — | 106.97266 | 0.00350 | 0.35666 | 0.37412 | 0 |  |  |
| 19:38:40 | fault | 0.39179 | 1.00148 | 1.00000 | — | 122.17188 | 0.00876 | 0.48383 | 0.40154 | 0 |  |  |
| 19:39:10 | fault | 0.84448 | 0.98684 | 1.00000 | — | 122.17969 | 0.00142 | 0.43427 | 0.40809 | 0 |  |  |
| 19:39:40 | fault | 0.84446 | 1.00104 | 1.00000 | — | 122.17969 | 0.00146 | 0.43427 | 0.41245 | 0 |  |  |
| 19:40:11 | fault | 0.84448 | 1.00108 | 1.00000 | — | 122.17969 | 0.00134 | 0.43427 | 0.41557 | 0 |  |  |
| 19:40:41 | fault | 0.84446 | 1.00119 | 1.00000 | — | 36.54297 | 0.00149 | 0.59551 | 0.43806 | 0 |  |  |

## Kết quả

Cảnh báo trước lỗi: 0. Trong ca lỗi: 0. HTTP 202: 0.
Điểm tổng hợp quyết định cảnh báo. Chỉ số lệch nhất là độ lệch chuẩn hóa lớn nhất. Redis, HTTP 5xx và độ trễ chỉ dùng đối chiếu. Dấu — biểu thị thiếu dữ liệu.

## Dữ liệu gốc

```json
{
  "calibration": {
    "adapted": {
      "cpu_usage_cores": {
        "mean": 0.007274,
        "scale": 0.003317,
        "n": 6
      },
      "memory_working_set_mb": {
        "mean": 107.167969,
        "scale": 9.283532,
        "n": 7
      },
      "memory_failure_rate": {
        "mean": 0.0,
        "scale": 1.0,
        "n": 6
      },
      "network_receive_bps": {
        "mean": 3182.088497,
        "scale": 928.102561,
        "n": 7
      },
      "network_transmit_bps": {
        "mean": 3835.548319,
        "scale": 1123.352975,
        "n": 7
      },
      "network_receive_error_rate": {
        "mean": 0.0,
        "scale": 1.0,
        "n": 7
      },
      "network_transmit_error_rate": {
        "mean": 0.0,
        "scale": 1.0,
        "n": 7
      },
      "network_receive_drop_rate": {
        "mean": 0.0,
        "scale": 1.0,
        "n": 7
      },
      "req_rate": {
        "mean": 3.203022,
        "scale": 0.392708,
        "n": 7
      }
    },
    "skipped": [],
    "history_rows": 7
  },
  "rows": [
    {
      "time": "2026-12-30T19:37:02+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.004449734863461615,
        "memory_working_set_mb": 107.16796875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 4197.207949587978,
        "network_transmit_bps": 5055.511391177896,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.377927907907018,
        "latency_avg": 0.0014972645065810006
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 4197.207949587978,
        "normal": 3182.0885,
        "z_scaled": 1.09,
        "raw_score": 0.381568,
        "smoothed_score": 0.381568,
        "threshold": 0.454153,
        "window_filled": 1,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 1.0,
      "errors": null
    },
    {
      "time": "2026-12-30T19:37:32+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.005319395317500422,
        "memory_working_set_mb": 106.97265625,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 4163.480622584351,
        "network_transmit_bps": 4946.281207562937,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.2445165448121074,
        "latency_avg": 0.001514783178133992
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 4163.480622584351,
        "normal": 3182.0885,
        "z_scaled": 1.06,
        "raw_score": 0.38412,
        "smoothed_score": 0.382844,
        "threshold": 0.454153,
        "window_filled": 2,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 1.0,
      "errors": null
    },
    {
      "time": "2026-12-30T19:38:02+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.003496974696023621,
        "memory_working_set_mb": 106.97265625,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 3257.9047506783695,
        "network_transmit_bps": 3908.80150385805,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.200071112691393,
        "latency_avg": 0.0014682135273586835
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 0.003496974696023621,
        "normal": 0.0073,
        "z_scaled": -1.14,
        "raw_score": 0.35666,
        "smoothed_score": 0.374116,
        "threshold": 0.454153,
        "window_filled": 3,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 1.0,
      "errors": null
    },
    {
      "time": "2026-12-30T19:38:40+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.008760883333333332,
        "memory_working_set_mb": 122.171875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 460.2880522367324,
        "network_transmit_bps": 499.71468000370476,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.3917866666666666,
        "latency_avg": 1.0014757795749083
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 0.3917866666666666,
        "normal": 3.203,
        "z_scaled": -7.16,
        "raw_score": 0.483833,
        "smoothed_score": 0.401545,
        "threshold": 0.454153,
        "window_filled": 4,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 1.0,
      "errors": null
    },
    {
      "time": "2026-12-30T19:39:10+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.0014234382266315293,
        "memory_working_set_mb": 122.1796875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 903.5647186789281,
        "network_transmit_bps": 1082.5917136359142,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.8444819769767545,
        "latency_avg": 0.9868426338657689
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 0.8444819769767545,
        "normal": 3.203,
        "z_scaled": -6.01,
        "raw_score": 0.434268,
        "smoothed_score": 0.40809,
        "threshold": 0.454153,
        "window_filled": 5,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 1.0,
      "errors": null
    },
    {
      "time": "2026-12-30T19:39:40+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.0014572235262101591,
        "memory_working_set_mb": 122.1796875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 871.3028805592382,
        "network_transmit_bps": 1071.1341448716403,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.8444632102935621,
        "latency_avg": 1.0010373937624728
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 0.8444632102935621,
        "normal": 3.203,
        "z_scaled": -6.01,
        "raw_score": 0.434268,
        "smoothed_score": 0.412453,
        "threshold": 0.454153,
        "window_filled": 6,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 1.0,
      "errors": null
    },
    {
      "time": "2026-12-30T19:40:11+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.0013383845645110275,
        "memory_working_set_mb": 122.1796875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 849.0021302836641,
        "network_transmit_bps": 1049.0245543222334,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.8444819769767545,
        "latency_avg": 1.001080401973396
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 0.8444819769767545,
        "normal": 3.203,
        "z_scaled": -6.01,
        "raw_score": 0.434268,
        "smoothed_score": 0.415569,
        "threshold": 0.454153,
        "window_filled": 7,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 1.0,
      "errors": null
    },
    {
      "time": "2026-12-30T19:40:41+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.0014907489432787453,
        "memory_working_set_mb": 36.54296875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 873.4043435013263,
        "network_transmit_bps": 1067.5563660477453,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.8444632102935621,
        "latency_avg": 1.0011862233684377
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 36.54296875,
        "normal": 107.168,
        "z_scaled": -7.61,
        "raw_score": 0.595512,
        "smoothed_score": 0.438062,
        "threshold": 0.454153,
        "window_filled": 8,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 1.0,
      "errors": null
    }
  ],
  "alerts": [],
  "states": {},
  "errors": [],
  "events": [
    "2026-12-30T19:35:47+07:00"
  ]
}
```