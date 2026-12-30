# 07-slow-release — k3s

Thời gian bắt đầu 2026-12-30T19:15:21+07:00.

Isolation Forest v2 dùng 9 chỉ số, ngưỡng 0,454153, trung bình tối đa 12 mẫu. Hai lần vượt ngưỡng liên tiếp kích hoạt POST /api/alerts. Chu kỳ 30 giây, gửi lại sau 120 giây. Hiệu chỉnh trên 7 mẫu cách 10 giây, điền 0 cho dữ liệu thiếu. Tải tuần tự 3 req/s, tỷ lệ menu/health/order 5:3:2. Ca 09 chạy hai luồng với mục tiêu 40 req/s mỗi luồng. Ca 08 tạm dừng Redis 150 giây. Không duyệt đề xuất sửa.

Gây lỗi: 2026-12-30T19:17:36+07:00. Phục hồi: 2026-12-30T19:19:00+07:00.
Log lỗi Redis: N/A. Số request theo mục tiêu tải/mã HTTP: {'3/200': 424, '3/502': 11}.

| Giờ | Giai đoạn | req/s | TB (s) | Redis | 5xx/s | RAM MiB | CPU | Điểm gốc | Điểm TB | Liên tiếp | Chỉ số lệch nhất | Alert |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 19:16:36 | normal | 3.28896 | 0.00149 | 1.00000 | — | 17.24609 | 0.00553 | 0.41595 | 0.41595 | 0 |  |  |
| 19:17:06 | normal | 3.33341 | 0.00157 | 1.00000 | — | 17.25000 | 0.00459 | 0.37538 | 0.39567 | 0 |  |  |
| 19:17:36 | normal | 3.42230 | 0.00152 | 1.00000 | — | 17.24609 | 0.00462 | 0.37370 | 0.38834 | 0 |  |  |
| 19:18:14 | fault | 0.42803 | 0.93010 | 1.00000 | — | 39.64062 | 0.01346 | 0.67134 | 0.45909 | 1 | memory_working_set_mb |  |
| 19:18:45 | fault | 0.86319 | 0.97650 | 1.00000 | — | 39.67969 | 0.00148 | 0.56288 | 0.47985 | 2 | memory_working_set_mb | 202 |

## Kết quả

Cảnh báo trước lỗi: 0. Trong ca lỗi: 1. HTTP 202: 1.
Điểm tổng hợp quyết định cảnh báo. Chỉ số lệch nhất là độ lệch chuẩn hóa lớn nhất. Redis, HTTP 5xx và độ trễ chỉ dùng đối chiếu. Dấu — biểu thị thiếu dữ liệu.

### 2026-12-30T19:18:45+07:00 · fault · memory_working_set_mb

Độ trễ từ lúc gây lỗi: 68.1 giây. API: 202 {"thread_id":"alert-2519e384047dda4ea7f50edd","status":"accepted"}
Classifier: APP_DEPENDENCY_FAILURE (0.09354923392661212). Router: evidence_risk_ml_proxy → strong.
LLM: 8 lượt. Bước tiếp theo: [].
Chẩn đoán: {'category': 'OTHER', 'target_deployment': 'shop-api', 'target_pod': 'shop-api-6867697fd5-zrspw', 'root_cause': 'Application is consuming more memory than usual, causing elevated memory_working_set_mb (≈40\u202fMi) compared to its 64\u202fMi request and baseline ~17\u202fMi.', 'evidence': ['"memory_working_set_mb": 39.6796875, "normal": 17.2305', 'Requests: cpu=50m memory=64Mi', 'Limits: cpu=300m memory=256Mi', 'Condition Ready=False: ContainersNotReady containers with unready status: [shop-api]', 'INFO: starting shop-api v1 (Coffee Shop (Demo)), redis=redis:6379'], 'fixable_in_cluster': False, 'confidence': 0.92}
Đề xuất: None
Trạng thái cuối: {'node': 'escalate', 'title': 'Chuyển cho người xử lý', 'detail': 'Nguyên nhân nằm ngoài phạm vi agent được sửa: Application is consuming more memory than usual, causing elevated memory_working_set_mb (≈40\u202fMi) compared to its 64\u202fMi request and baseline ~17\u202fMi.\nEvent: đã ghi Event AgentEscalated lên Pod/shop-api-6867697fd5-zrspw', 'tool_name': None, 'duration_ms': None}

Lượt đo gián đoạn do lỗi ghi báo cáo. Xem dữ liệu gốc.

## Dữ liệu gốc

```json
{
  "calibration": {
    "adapted": {
      "cpu_usage_cores": {
        "mean": 0.005229,
        "scale": 0.001562,
        "n": 7
      },
      "memory_working_set_mb": {
        "mean": 17.230469,
        "scale": 0.861523,
        "n": 7
      },
      "memory_failure_rate": {
        "mean": 0.0,
        "scale": 1.0,
        "n": 7
      },
      "network_receive_bps": {
        "mean": 2811.660201,
        "scale": 1276.329203,
        "n": 7
      },
      "network_transmit_bps": {
        "mean": 3311.814106,
        "scale": 1489.612187,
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
        "mean": 2.577892,
        "scale": 0.890212,
        "n": 7
      }
    },
    "skipped": [],
    "history_rows": 7
  },
  "rows": [
    {
      "time": "2026-12-30T19:16:36+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.005527017805074763,
        "memory_working_set_mb": 17.24609375,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 2782.9979963384867,
        "network_transmit_bps": 3277.6385553295363,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.288961976932821,
        "latency_avg": 0.0014918855677761539
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 3.288961976932821,
        "normal": 2.5779,
        "z_scaled": 0.8,
        "raw_score": 0.41595,
        "smoothed_score": 0.41595,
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
      "time": "2026-12-30T19:17:06+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.004592401853375877,
        "memory_working_set_mb": 17.25,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 2839.8623617012545,
        "network_transmit_bps": 3445.0375574748036,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.333407409053535,
        "latency_avg": 0.0015690351268373586
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 3.333407409053535,
        "normal": 2.5779,
        "z_scaled": 0.85,
        "raw_score": 0.375384,
        "smoothed_score": 0.395667,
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
      "time": "2026-12-30T19:17:36+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.004615874322234185,
        "memory_working_set_mb": 17.24609375,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 3024.6425584380495,
        "network_transmit_bps": 3595.1493666396436,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.4222982732949627,
        "latency_avg": 0.0015234802077110862
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 3.4222982732949627,
        "normal": 2.5779,
        "z_scaled": 0.95,
        "raw_score": 0.3737,
        "smoothed_score": 0.388345,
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
      "time": "2026-12-30T19:18:14+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.013457753846286166,
        "memory_working_set_mb": 39.640625,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 384.51816362053955,
        "network_transmit_bps": 489.76637075718,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.42802777777777773,
        "latency_avg": 0.9300952355614237
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 39.640625,
        "normal": 17.2305,
        "z_scaled": 26.01,
        "raw_score": 0.671336,
        "smoothed_score": 0.459093,
        "threshold": 0.454153,
        "window_filled": 4,
        "smoothing_window": 12
      },
      "feature": "memory_working_set_mb",
      "streak": 1,
      "redis": 1.0,
      "errors": null
    },
    {
      "time": "2026-12-30T19:18:45+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.0014754496450872599,
        "memory_working_set_mb": 39.6796875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 893.662780751277,
        "network_transmit_bps": 1134.89971486994,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.8631851078172107,
        "latency_avg": 0.9764964373315506
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 39.6796875,
        "normal": 17.2305,
        "z_scaled": 26.06,
        "raw_score": 0.56288,
        "smoothed_score": 0.47985,
        "threshold": 0.454153,
        "window_filled": 5,
        "smoothing_window": 12
      },
      "feature": "memory_working_set_mb",
      "streak": 2,
      "redis": 1.0,
      "errors": null,
      "alert": "202"
    }
  ],
  "alerts": [
    {
      "time": "2026-12-30T19:18:45+07:00",
      "phase": "fault",
      "metric": "memory_working_set_mb",
      "response": "202 {\"thread_id\":\"alert-2519e384047dda4ea7f50edd\",\"status\":\"accepted\"}",
      "delay": 68.1,
      "id": "alert-2519e384047dda4ea7f50edd"
    }
  ],
  "states": {
    "alert-2519e384047dda4ea7f50edd": {
      "classifier_label": "APP_DEPENDENCY_FAILURE",
      "classifier_confidence": 0.09354923392661212,
      "routing_method": "evidence_risk_ml_proxy",
      "routing_reason": null,
      "router_tier": "strong",
      "model_strong_probability": 0.9999995532825497,
      "usage_log": [
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1125,
          "output": 78
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1272,
          "output": 67
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1498,
          "output": 70
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1666,
          "output": 111
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1812,
          "output": 157
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1913,
          "output": 391
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 2056,
          "output": 1029
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1854,
          "output": 806
        }
      ],
      "diagnosis": {
        "category": "OTHER",
        "target_deployment": "shop-api",
        "target_pod": "shop-api-6867697fd5-zrspw",
        "root_cause": "Application is consuming more memory than usual, causing elevated memory_working_set_mb (≈40 Mi) compared to its 64 Mi request and baseline ~17 Mi.",
        "evidence": [
          "\"memory_working_set_mb\": 39.6796875, \"normal\": 17.2305",
          "Requests: cpu=50m memory=64Mi",
          "Limits: cpu=300m memory=256Mi",
          "Condition Ready=False: ContainersNotReady containers with unready status: [shop-api]",
          "INFO: starting shop-api v1 (Coffee Shop (Demo)), redis=redis:6379"
        ],
        "fixable_in_cluster": false,
        "confidence": 0.92
      },
      "proposal": null,
      "outcome": "escalated",
      "next": [],
      "last": {
        "node": "escalate",
        "title": "Chuyển cho người xử lý",
        "detail": "Nguyên nhân nằm ngoài phạm vi agent được sửa: Application is consuming more memory than usual, causing elevated memory_working_set_mb (≈40 Mi) compared to its 64 Mi request and baseline ~17 Mi.\nEvent: đã ghi Event AgentEscalated lên Pod/shop-api-6867697fd5-zrspw",
        "tool_name": null,
        "duration_ms": null
      }
    }
  },
  "errors": [
    "Traceback (most recent call last):\n  File \"<stdin>\", line 108, in run\n  File \"<stdin>\", line 81, in sample\n  File \"<stdin>\", line 53, in report\nTypeError: object of type 'NoneType' has no len()\n"
  ],
  "events": [
    "2026-12-30T19:15:21+07:00"
  ]
}
```