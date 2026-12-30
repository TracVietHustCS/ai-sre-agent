# 10-memory-leak — k3s

Thời gian bắt đầu 2026-12-30T19:29:42+07:00.

Isolation Forest v2 dùng 9 chỉ số, ngưỡng 0,454153, trung bình tối đa 12 mẫu. Hai lần vượt ngưỡng liên tiếp kích hoạt POST /api/alerts. Chu kỳ 30 giây, gửi lại sau 120 giây. Hiệu chỉnh trên 7 mẫu cách 10 giây, điền 0 cho dữ liệu thiếu. Tải tuần tự 3 req/s, tỷ lệ menu/health/order 5:3:2. Ca 09 chạy hai luồng với mục tiêu 40 req/s mỗi luồng. Ca 08 tạm dừng Redis 150 giây. Không duyệt đề xuất sửa.

Gây lỗi: 2026-12-30T19:31:58+07:00. Phục hồi: 2026-12-30T19:35:47+07:00.
Log lỗi Redis: 10}. Số request theo mục tiêu tải/mã HTTP: {'3/200': 1002, '3/502': 10}.

| Giờ | Giai đoạn | req/s | TB (s) | Redis | 5xx/s | RAM MiB | CPU | Điểm gốc | Điểm TB | Liên tiếp | Chỉ số lệch nhất | Alert |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 19:30:57 | normal | 3.33356 | 0.00152 | 1.00000 | 0.00000 | 18.80078 | 0.00527 | 0.37084 | 0.37084 | 0 |  |  |
| 19:31:28 | normal | 3.33356 | 0.00154 | 1.00000 | 0.00000 | 18.80078 | 0.00442 | 0.37092 | 0.37088 | 0 |  |  |
| 19:31:58 | normal | 3.26696 | 0.00158 | 1.00000 | 0.00000 | 18.80078 | 0.00496 | 0.36951 | 0.37043 | 0 |  |  |
| 19:32:35 | fault | 1.64051 | 0.00155 | 1.00000 | — | 42.05078 | 0.01057 | 0.51867 | 0.40749 | 0 |  |  |
| 19:33:05 | fault | 3.20007 | 0.00154 | 1.00000 | — | 50.08984 | 0.00535 | 0.51933 | 0.42985 | 0 |  |  |
| 19:33:36 | fault | 3.15570 | 0.00142 | 1.00000 | — | 61.12109 | 0.00638 | 0.51788 | 0.44453 | 0 |  |  |
| 19:34:06 | fault | 3.37785 | 0.00147 | 1.00000 | — | 71.11719 | 0.00454 | 0.51840 | 0.45508 | 1 | memory_working_set_mb |  |
| 19:34:36 | fault | 3.48897 | 0.00149 | 1.00000 | — | 81.14844 | 0.00676 | 0.51911 | 0.46308 | 2 | memory_working_set_mb | 202 |
| 19:35:06 | fault | 3.46682 | 0.00149 | 1.00000 | — | 93.17578 | 0.00868 | 0.51911 | 0.46931 | 3 | memory_working_set_mb |  |
| 19:35:36 | fault | 3.33341 | 0.00158 | 1.00000 | — | 104.43750 | 0.00844 | 0.51938 | 0.47431 | 4 | memory_working_set_mb |  |

## Kết quả

Cảnh báo trước lỗi: 0. Trong ca lỗi: 1. HTTP 202: 1.
Điểm tổng hợp quyết định cảnh báo. Chỉ số lệch nhất là độ lệch chuẩn hóa lớn nhất. Redis, HTTP 5xx và độ trễ chỉ dùng đối chiếu. Dấu — biểu thị thiếu dữ liệu.

### 2026-12-30T19:34:36+07:00 · fault · memory_working_set_mb

Độ trễ từ lúc gây lỗi: 158.0 giây. API: 202 {"thread_id":"alert-d76807b49056a296ce4baf01","status":"accepted"}
Classifier: APP_DEPENDENCY_FAILURE (0.09295427413120755). Router: evidence_risk_ml_proxy → strong.
LLM: 6 lượt. Bước tiếp theo: ['approval'].
Chẩn đoán: {'category': 'OTHER', 'target_deployment': 'shop-api', 'target_pod': 'shop-api-866b5767b7-6b4mt', 'root_cause': "Memory request (64\u202fMi) is lower than the pod's actual working‑set (~81\u202fMi), causing the observed memory usage anomaly.", 'evidence': ['"memory_working_set_mb": 81.1484375', 'Requests: cpu=50m memory=64Mi', '"normal": 19.0859'], 'fixable_in_cluster': True, 'confidence': 0.95}
Đề xuất: {'action': 'patch_pod_template', 'tool_args': {'namespace': 'demo', 'deployment': 'shop-api', 'patch': {'containers': {'shop-api': {'resources': {'requests': {'memory': '128Mi'}}}}}}, 'summary': 'Increase shop-api container memory request to 128Mi to exceed observed working set (~81Mi) and prevent OOM-related anomalies.', 'risk': 'low', 'values_are_guesses': True}
Trạng thái cuối: {'node': 'propose', 'title': 'Đề xuất: patch_pod_template', 'detail': 'Increase shop-api container memory request to 128Mi to exceed observed working set (~81Mi) and prevent OOM-related anomalies.\n\n--- before\n+++ after\n@@ -58,5 +58,5 @@\n       requests:\n         cpu: 50m\n-        memory: 64Mi\n+        memory: 128Mi\n     terminationMessagePath: /dev/termination-log\n     terminationMessagePolicy: File', 'tool_name': 'patch_pod_template', 'duration_ms': None}

## Dữ liệu gốc

```json
{
  "calibration": {
    "adapted": {
      "cpu_usage_cores": {
        "mean": 0.023041,
        "scale": 0.020956,
        "n": 7
      },
      "memory_working_set_mb": {
        "mean": 19.085938,
        "scale": 0.954297,
        "n": 7
      },
      "memory_failure_rate": {
        "mean": 0.0,
        "scale": 1.0,
        "n": 7
      },
      "network_receive_bps": {
        "mean": 9840.256798,
        "scale": 19781.326659,
        "n": 7
      },
      "network_transmit_bps": {
        "mean": 11588.242699,
        "scale": 23104.935805,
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
        "mean": 13.645354,
        "scale": 14.514502,
        "n": 7
      }
    },
    "skipped": [],
    "history_rows": 7
  },
  "rows": [
    {
      "time": "2026-12-30T19:30:57+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.005273079049198477,
        "memory_working_set_mb": 18.80078125,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 4176.646706586826,
        "network_transmit_bps": 5033.008982035928,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.333555570371358,
        "latency_avg": 0.0015157029532808035
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 0.005273079049198477,
        "normal": 0.023,
        "z_scaled": -0.85,
        "raw_score": 0.370841,
        "smoothed_score": 0.370841,
        "threshold": 0.454153,
        "window_filled": 1,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 1.0,
      "errors": 0.0
    },
    {
      "time": "2026-12-30T19:31:28+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.004418346493365462,
        "memory_working_set_mb": 18.80078125,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 2466.7250000000004,
        "network_transmit_bps": 2887.025,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.333555570371358,
        "latency_avg": 0.001542568067040217
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 0.004418346493365462,
        "normal": 0.023,
        "z_scaled": -0.89,
        "raw_score": 0.370917,
        "smoothed_score": 0.370879,
        "threshold": 0.454153,
        "window_filled": 2,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 1.0,
      "errors": 0.0
    },
    {
      "time": "2026-12-30T19:31:58+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.004961813123254005,
        "memory_working_set_mb": 18.80078125,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 3533.5513474783,
        "network_transmit_bps": 4229.521549524622,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.266957062850031,
        "latency_avg": 0.0015812472244395976
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 0.004961813123254005,
        "normal": 0.023,
        "z_scaled": -0.86,
        "raw_score": 0.369515,
        "smoothed_score": 0.370425,
        "threshold": 0.454153,
        "window_filled": 3,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 1.0,
      "errors": 0.0
    },
    {
      "time": "2026-12-30T19:32:35+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.010566891666666665,
        "memory_working_set_mb": 42.05078125,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 639.925,
        "network_transmit_bps": 739.5666666666666,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 1.6405122222222221,
        "latency_avg": 0.0015546964517659297
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 42.05078125,
        "normal": 19.0859,
        "z_scaled": 24.06,
        "raw_score": 0.518669,
        "smoothed_score": 0.407486,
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
      "time": "2026-12-30T19:33:05+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.005345956786177872,
        "memory_working_set_mb": 50.08984375,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 3394.9680598747927,
        "network_transmit_bps": 4022.166666666667,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.200071112691393,
        "latency_avg": 0.0015363862499826711
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 50.08984375,
        "normal": 19.0859,
        "z_scaled": 32.49,
        "raw_score": 0.519329,
        "smoothed_score": 0.429854,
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
      "time": "2026-12-30T19:33:36+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.006381991849243609,
        "memory_working_set_mb": 61.12109375,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 2546.465325784852,
        "network_transmit_bps": 3074.3290813909416,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.155695808702609,
        "latency_avg": 0.0014161750420921442
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 61.12109375,
        "normal": 19.0859,
        "z_scaled": 44.05,
        "raw_score": 0.517884,
        "smoothed_score": 0.444526,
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
      "time": "2026-12-30T19:34:06+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.004538918687417825,
        "memory_working_set_mb": 71.1171875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 4080.7785619761803,
        "network_transmit_bps": 4864.799294221439,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.3778528411742483,
        "latency_avg": 0.0014669268486230927
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 71.1171875,
        "normal": 19.0859,
        "z_scaled": 54.52,
        "raw_score": 0.518401,
        "smoothed_score": 0.455079,
        "threshold": 0.454153,
        "window_filled": 7,
        "smoothing_window": 12
      },
      "feature": "memory_working_set_mb",
      "streak": 1,
      "redis": 1.0,
      "errors": null
    },
    {
      "time": "2026-12-30T19:34:36+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.006758910507012734,
        "memory_working_set_mb": 81.1484375,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 3365.4759417639884,
        "network_transmit_bps": 3944.556612992017,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.488966421476033,
        "latency_avg": 0.001487488076491222
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 81.1484375,
        "normal": 19.0859,
        "z_scaled": 65.03,
        "raw_score": 0.519107,
        "smoothed_score": 0.463083,
        "threshold": 0.454153,
        "window_filled": 8,
        "smoothing_window": 12
      },
      "feature": "memory_working_set_mb",
      "streak": 2,
      "redis": 1.0,
      "errors": null,
      "alert": "202"
    },
    {
      "time": "2026-12-30T19:35:06+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.00868458297766886,
        "memory_working_set_mb": 93.17578125,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 3355.798934396952,
        "network_transmit_bps": 4004.665997936262,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.466820747588782,
        "latency_avg": 0.0014946778526045352
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 93.17578125,
        "normal": 19.0859,
        "z_scaled": 77.64,
        "raw_score": 0.519107,
        "smoothed_score": 0.469308,
        "threshold": 0.454153,
        "window_filled": 9,
        "smoothing_window": 12
      },
      "feature": "memory_working_set_mb",
      "streak": 3,
      "redis": 1.0,
      "errors": null
    },
    {
      "time": "2026-12-30T19:35:36+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.008435195835098972,
        "memory_working_set_mb": 104.4375,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 4319.394781169657,
        "network_transmit_bps": 5037.176039481073,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.3334074090535344,
        "latency_avg": 0.0015785668867465575
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 104.4375,
        "normal": 19.0859,
        "z_scaled": 89.44,
        "raw_score": 0.519384,
        "smoothed_score": 0.474315,
        "threshold": 0.454153,
        "window_filled": 10,
        "smoothing_window": 12
      },
      "feature": "memory_working_set_mb",
      "streak": 4,
      "redis": 1.0,
      "errors": null
    }
  ],
  "alerts": [
    {
      "time": "2026-12-30T19:34:36+07:00",
      "phase": "fault",
      "metric": "memory_working_set_mb",
      "response": "202 {\"thread_id\":\"alert-d76807b49056a296ce4baf01\",\"status\":\"accepted\"}",
      "delay": 158.0,
      "id": "alert-d76807b49056a296ce4baf01"
    }
  ],
  "states": {
    "alert-d76807b49056a296ce4baf01": {
      "classifier_label": "APP_DEPENDENCY_FAILURE",
      "classifier_confidence": 0.09295427413120755,
      "routing_method": "evidence_risk_ml_proxy",
      "routing_reason": null,
      "router_tier": "strong",
      "model_strong_probability": 0.999999585454703,
      "usage_log": [
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1125,
          "output": 75
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1274,
          "output": 109
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1472,
          "output": 100
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1649,
          "output": 478
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1453,
          "output": 458
        },
        {
          "node": "propose",
          "tier": "strong",
          "input": 3918,
          "output": 283
        }
      ],
      "diagnosis": {
        "category": "OTHER",
        "target_deployment": "shop-api",
        "target_pod": "shop-api-866b5767b7-6b4mt",
        "root_cause": "Memory request (64 Mi) is lower than the pod's actual working‑set (~81 Mi), causing the observed memory usage anomaly.",
        "evidence": [
          "\"memory_working_set_mb\": 81.1484375",
          "Requests: cpu=50m memory=64Mi",
          "\"normal\": 19.0859"
        ],
        "fixable_in_cluster": true,
        "confidence": 0.95
      },
      "proposal": {
        "action": "patch_pod_template",
        "tool_args": {
          "namespace": "demo",
          "deployment": "shop-api",
          "patch": {
            "containers": {
              "shop-api": {
                "resources": {
                  "requests": {
                    "memory": "128Mi"
                  }
                }
              }
            }
          }
        },
        "summary": "Increase shop-api container memory request to 128Mi to exceed observed working set (~81Mi) and prevent OOM-related anomalies.",
        "risk": "low",
        "values_are_guesses": true
      },
      "outcome": null,
      "next": [
        "approval"
      ],
      "last": {
        "node": "propose",
        "title": "Đề xuất: patch_pod_template",
        "detail": "Increase shop-api container memory request to 128Mi to exceed observed working set (~81Mi) and prevent OOM-related anomalies.\n\n--- before\n+++ after\n@@ -58,5 +58,5 @@\n       requests:\n         cpu: 50m\n-        memory: 64Mi\n+        memory: 128Mi\n     terminationMessagePath: /dev/termination-log\n     terminationMessagePolicy: File",
        "tool_name": "patch_pod_template",
        "duration_ms": null
      }
    }
  },
  "errors": [],
  "events": [
    "2026-12-30T19:29:42+07:00"
  ]
}
```