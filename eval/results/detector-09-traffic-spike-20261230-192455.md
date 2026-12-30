# 09-traffic-spike — k3s

Thời gian bắt đầu 2026-12-30T19:24:55+07:00.

Isolation Forest v2 dùng 9 chỉ số, ngưỡng 0,454153, trung bình tối đa 12 mẫu. Hai lần vượt ngưỡng liên tiếp kích hoạt POST /api/alerts. Chu kỳ 30 giây, gửi lại sau 120 giây. Hiệu chỉnh trên 7 mẫu cách 10 giây, điền 0 cho dữ liệu thiếu. Tải tuần tự 3 req/s, tỷ lệ menu/health/order 5:3:2. Ca 09 chạy hai luồng với mục tiêu 40 req/s mỗi luồng. Ca 08 tạm dừng Redis 150 giây. Không duyệt đề xuất sửa.

Gây lỗi: 2026-12-30T19:27:11+07:00. Phục hồi: 2026-12-30T19:29:42+07:00.
Log lỗi Redis: 0. Số request theo mục tiêu tải/mã HTTP: {'3/200': 376, '40/200': 7390}.

| Giờ | Giai đoạn | req/s | TB (s) | Redis | 5xx/s | RAM MiB | CPU | Điểm gốc | Điểm TB | Liên tiếp | Chỉ số lệch nhất | Alert |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 19:26:11 | normal | 3.17792 | 0.00155 | 1.00000 | 0.00000 | 18.47266 | 0.00545 | 0.48630 | 0.48630 | 1 | network_receive_bps |  |
| 19:26:41 | normal | 3.17792 | 0.00165 | 1.00000 | 0.00000 | 18.47266 | 0.00562 | 0.48910 | 0.48770 | 2 | network_receive_bps | 202 |
| 19:27:11 | normal | 3.22237 | 0.00156 | 1.00000 | 0.00000 | 18.46484 | 0.00567 | 0.45703 | 0.47748 | 3 | cpu_usage_cores |  |
| 19:27:41 | fault | 24.40108 | 0.00184 | 1.00000 | 0.00000 | 18.75000 | 0.04166 | 0.85111 | 0.57088 | 4 | network_receive_bps |  |
| 19:28:11 | fault | 49.31221 | 0.00184 | 1.00000 | 0.00000 | 19.23047 | 0.07524 | 0.85686 | 0.62808 | 5 | req_rate |  |
| 19:28:42 | fault | 49.28998 | 0.00187 | 1.00000 | 0.00000 | 19.64453 | 0.07614 | 0.85563 | 0.66600 | 6 | network_receive_bps | 202 |
| 19:29:12 | fault | 49.75887 | 0.00189 | 1.00000 | 0.00000 | 19.64062 | 0.07658 | 0.85584 | 0.69312 | 7 | network_receive_bps |  |
| 19:29:42 | fault | 49.60110 | 0.00191 | 1.00000 | 0.00000 | 19.69922 | 0.07393 | 0.85584 | 0.71346 | 8 | network_receive_bps |  |

## Kết quả

Cảnh báo trước lỗi: 1. Trong ca lỗi: 1. HTTP 202: 2.
Điểm tổng hợp quyết định cảnh báo. Chỉ số lệch nhất là độ lệch chuẩn hóa lớn nhất. Redis, HTTP 5xx và độ trễ chỉ dùng đối chiếu. Dấu — biểu thị thiếu dữ liệu.

### 2026-12-30T19:26:41+07:00 · normal · network_receive_bps

Độ trễ từ lúc gây lỗi: None giây. API: 202 {"thread_id":"alert-1536d2b472f5b561305957db","status":"accepted"}
Classifier: APP_DEPENDENCY_FAILURE (0.09347196350274714). Router: evidence_risk_ml_proxy → strong.
LLM: 7 lượt. Bước tiếp theo: [].
Chẩn đoán: {'category': 'HEALTHY', 'target_deployment': 'shop-api', 'target_pod': 'shop-api-6867697fd5-zrspw', 'root_cause': 'Pod is running normally with no errors; the elevated network_receive_bps is due to normal request traffic, not a failure.', 'evidence': ['Phase: Running   Node: ed40e51947ce', 'Container shop-api: Image: python:3.12-slim', 'State: Running', 'Restarts: 0', 'Normal | Started | x1 | Started container shop-api', '10.42.0.1 - "GET /healthz HTTP/1.1" 200 -', '10.42.0.7 - "GET /api/menu HTTP/1.1" 200 -', '10.42.0.7 - "POST /api/order HTTP/1.1" 200 -'], 'fixable_in_cluster': False, 'confidence': 0.96}
Đề xuất: None
Trạng thái cuối: {'node': 'propose', 'title': 'Không có lỗi', 'detail': 'Pod is running normally with no errors; the elevated network_receive_bps is due to normal request traffic, not a failure.', 'tool_name': None, 'duration_ms': None}

### 2026-12-30T19:28:42+07:00 · fault · network_receive_bps

Độ trễ từ lúc gây lỗi: 90.3 giây. API: 202 {"thread_id":"alert-1536d2b472f5b561305957db","status":"already_received"}
Classifier: APP_DEPENDENCY_FAILURE (0.09347196350274714). Router: evidence_risk_ml_proxy → strong.
LLM: 7 lượt. Bước tiếp theo: [].
Chẩn đoán: {'category': 'HEALTHY', 'target_deployment': 'shop-api', 'target_pod': 'shop-api-6867697fd5-zrspw', 'root_cause': 'Pod is running normally with no errors; the elevated network_receive_bps is due to normal request traffic, not a failure.', 'evidence': ['Phase: Running   Node: ed40e51947ce', 'Container shop-api: Image: python:3.12-slim', 'State: Running', 'Restarts: 0', 'Normal | Started | x1 | Started container shop-api', '10.42.0.1 - "GET /healthz HTTP/1.1" 200 -', '10.42.0.7 - "GET /api/menu HTTP/1.1" 200 -', '10.42.0.7 - "POST /api/order HTTP/1.1" 200 -'], 'fixable_in_cluster': False, 'confidence': 0.96}
Đề xuất: None
Trạng thái cuối: {'node': 'propose', 'title': 'Không có lỗi', 'detail': 'Pod is running normally with no errors; the elevated network_receive_bps is due to normal request traffic, not a failure.', 'tool_name': None, 'duration_ms': None}

## Dữ liệu gốc

```json
{
  "calibration": {
    "adapted": {
      "cpu_usage_cores": {
        "mean": 0.003853,
        "scale": 0.001547,
        "n": 7
      },
      "memory_working_set_mb": {
        "mean": 18.460938,
        "scale": 0.923047,
        "n": 7
      },
      "memory_failure_rate": {
        "mean": 0.0,
        "scale": 1.0,
        "n": 7
      },
      "network_receive_bps": {
        "mean": 2617.561248,
        "scale": 1131.136691,
        "n": 7
      },
      "network_transmit_bps": {
        "mean": 3188.612863,
        "scale": 1339.89608,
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
        "mean": 2.711171,
        "scale": 0.859526,
        "n": 7
      }
    },
    "skipped": [],
    "history_rows": 7
  },
  "rows": [
    {
      "time": "2026-12-30T19:26:11+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.005451773823058541,
        "memory_working_set_mb": 18.47265625,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 3921.865705588019,
        "network_transmit_bps": 4728.751880751601,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.17791901862305,
        "latency_avg": 0.0015509969293721138
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 3921.865705588019,
        "normal": 2617.5612,
        "z_scaled": 1.15,
        "raw_score": 0.486301,
        "smoothed_score": 0.486301,
        "threshold": 0.454153,
        "window_filled": 1,
        "smoothing_window": 12
      },
      "feature": "network_receive_bps",
      "streak": 1,
      "redis": 1.0,
      "errors": 0.0
    },
    {
      "time": "2026-12-30T19:26:41+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.0056183645472981,
        "memory_working_set_mb": 18.47265625,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 3930.1168038226706,
        "network_transmit_bps": 4713.852756393239,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.17791901862305,
        "latency_avg": 0.0016508211187470437
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 3930.1168038226706,
        "normal": 2617.5612,
        "z_scaled": 1.16,
        "raw_score": 0.489097,
        "smoothed_score": 0.487699,
        "threshold": 0.454153,
        "window_filled": 2,
        "smoothing_window": 12
      },
      "feature": "network_receive_bps",
      "streak": 2,
      "redis": 1.0,
      "errors": 0.0,
      "alert": "202"
    },
    {
      "time": "2026-12-30T19:27:11+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.00567013738250181,
        "memory_working_set_mb": 18.46484375,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 2810.3236623376624,
        "network_transmit_bps": 3382.8772662337665,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.2223654384639318,
        "latency_avg": 0.0015555045377776218
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 0.00567013738250181,
        "normal": 0.0039,
        "z_scaled": 1.17,
        "raw_score": 0.457029,
        "smoothed_score": 0.477476,
        "threshold": 0.454153,
        "window_filled": 3,
        "smoothing_window": 12
      },
      "feature": "cpu_usage_cores",
      "streak": 3,
      "redis": 1.0,
      "errors": 0.0
    },
    {
      "time": "2026-12-30T19:27:41+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.04166449551370902,
        "memory_working_set_mb": 18.75,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 37350.553113786445,
        "network_transmit_bps": 43914.55931375672,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 24.401084492644117,
        "latency_avg": 0.0018368244134444715
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 37350.553113786445,
        "normal": 2617.5612,
        "z_scaled": 30.71,
        "raw_score": 0.851112,
        "smoothed_score": 0.570885,
        "threshold": 0.454153,
        "window_filled": 4,
        "smoothing_window": 12
      },
      "feature": "network_receive_bps",
      "streak": 4,
      "redis": 1.0,
      "errors": 0.0
    },
    {
      "time": "2026-12-30T19:28:11+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.07524433374256305,
        "memory_working_set_mb": 19.23046875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 47284.54736356447,
        "network_transmit_bps": 55526.20004778539,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 49.312206937931954,
        "latency_avg": 0.0018433795475375854
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 49.312206937931954,
        "normal": 2.7112,
        "z_scaled": 54.22,
        "raw_score": 0.856865,
        "smoothed_score": 0.628081,
        "threshold": 0.454153,
        "window_filled": 5,
        "smoothing_window": 12
      },
      "feature": "req_rate",
      "streak": 5,
      "redis": 1.0,
      "errors": 0.0
    },
    {
      "time": "2026-12-30T19:28:42+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.07613581882669493,
        "memory_working_set_mb": 19.64453125,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 67018.65463577838,
        "network_transmit_bps": 78550.86936685762,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 49.2899842218716,
        "latency_avg": 0.0018738657186236954
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 67018.65463577838,
        "normal": 2617.5612,
        "z_scaled": 56.93,
        "raw_score": 0.855629,
        "smoothed_score": 0.666005,
        "threshold": 0.454153,
        "window_filled": 6,
        "smoothing_window": 12
      },
      "feature": "network_receive_bps",
      "streak": 6,
      "redis": 1.0,
      "errors": 0.0,
      "alert": "202"
    },
    {
      "time": "2026-12-30T19:29:12+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.07657522490143545,
        "memory_working_set_mb": 19.640625,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 67153.94572499148,
        "network_transmit_bps": 78739.13932099465,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 49.75887281374314,
        "latency_avg": 0.0018909020791101252
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 67153.94572499148,
        "normal": 2617.5612,
        "z_scaled": 57.05,
        "raw_score": 0.855835,
        "smoothed_score": 0.693124,
        "threshold": 0.454153,
        "window_filled": 7,
        "smoothing_window": 12
      },
      "feature": "network_receive_bps",
      "streak": 7,
      "redis": 1.0,
      "errors": 0.0
    },
    {
      "time": "2026-12-30T19:29:42+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.07393386324711256,
        "memory_working_set_mb": 19.69921875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 66963.63130563797,
        "network_transmit_bps": 78447.84866468843,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 49.60110224671659,
        "latency_avg": 0.001906767632184495
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 66963.63130563797,
        "normal": 2617.5612,
        "z_scaled": 56.89,
        "raw_score": 0.855835,
        "smoothed_score": 0.713463,
        "threshold": 0.454153,
        "window_filled": 8,
        "smoothing_window": 12
      },
      "feature": "network_receive_bps",
      "streak": 8,
      "redis": 1.0,
      "errors": 0.0
    }
  ],
  "alerts": [
    {
      "time": "2026-12-30T19:26:41+07:00",
      "phase": "normal",
      "metric": "network_receive_bps",
      "response": "202 {\"thread_id\":\"alert-1536d2b472f5b561305957db\",\"status\":\"accepted\"}",
      "delay": null,
      "id": "alert-1536d2b472f5b561305957db"
    },
    {
      "time": "2026-12-30T19:28:42+07:00",
      "phase": "fault",
      "metric": "network_receive_bps",
      "response": "202 {\"thread_id\":\"alert-1536d2b472f5b561305957db\",\"status\":\"already_received\"}",
      "delay": 90.3,
      "id": "alert-1536d2b472f5b561305957db"
    }
  ],
  "states": {
    "alert-1536d2b472f5b561305957db": {
      "classifier_label": "APP_DEPENDENCY_FAILURE",
      "classifier_confidence": 0.09347196350274714,
      "routing_method": "evidence_risk_ml_proxy",
      "routing_reason": null,
      "router_tier": "strong",
      "model_strong_probability": 0.9999995635272056,
      "usage_log": [
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1132,
          "output": 48
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1278,
          "output": 82
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1469,
          "output": 81
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 2001,
          "output": 311
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 3410,
          "output": 308
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 5457,
          "output": 482
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 5322,
          "output": 753
        }
      ],
      "diagnosis": {
        "category": "HEALTHY",
        "target_deployment": "shop-api",
        "target_pod": "shop-api-6867697fd5-zrspw",
        "root_cause": "Pod is running normally with no errors; the elevated network_receive_bps is due to normal request traffic, not a failure.",
        "evidence": [
          "Phase: Running   Node: ed40e51947ce",
          "Container shop-api: Image: python:3.12-slim",
          "State: Running",
          "Restarts: 0",
          "Normal | Started | x1 | Started container shop-api",
          "10.42.0.1 - \"GET /healthz HTTP/1.1\" 200 -",
          "10.42.0.7 - \"GET /api/menu HTTP/1.1\" 200 -",
          "10.42.0.7 - \"POST /api/order HTTP/1.1\" 200 -"
        ],
        "fixable_in_cluster": false,
        "confidence": 0.96
      },
      "proposal": null,
      "outcome": "no_issue",
      "next": [],
      "last": {
        "node": "propose",
        "title": "Không có lỗi",
        "detail": "Pod is running normally with no errors; the elevated network_receive_bps is due to normal request traffic, not a failure.",
        "tool_name": null,
        "duration_ms": null
      }
    }
  },
  "errors": [],
  "events": [
    "2026-12-30T19:24:55+07:00"
  ]
}
```