# 08-redis-stuck — k3s

Thời gian bắt đầu 2026-12-30T19:19:23+07:00.

Isolation Forest v2 dùng 9 chỉ số, ngưỡng 0,454153, trung bình tối đa 12 mẫu. Hai lần vượt ngưỡng liên tiếp kích hoạt POST /api/alerts. Chu kỳ 30 giây, gửi lại sau 120 giây. Hiệu chỉnh trên 7 mẫu cách 10 giây, điền 0 cho dữ liệu thiếu. Tải tuần tự 3 req/s, tỷ lệ menu/health/order 5:3:2. Ca 09 chạy hai luồng với mục tiêu 40 req/s mỗi luồng. Ca 08 tạm dừng Redis 150 giây. Không duyệt đề xuất sửa.

Gây lỗi: 2026-12-30T19:21:38+07:00. Phục hồi: 2026-12-30T19:24:10+07:00.
Log lỗi Redis: 63. Số request theo mục tiêu tải/mã HTTP: {'3/200': 423, '3/500': 14, '3/503': 20}.

| Giờ | Giai đoạn | req/s | TB (s) | Redis | 5xx/s | RAM MiB | CPU | Điểm gốc | Điểm TB | Liên tiếp | Chỉ số lệch nhất | Alert |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 19:20:38 | normal | 3.33341 | 0.00152 | 1.00000 | — | 57.66797 | 0.00535 | 0.39033 | 0.39033 | 0 |  |  |
| 19:21:08 | normal | 3.26681 | 0.00149 | 1.00000 | — | 57.66406 | 0.00443 | 0.37012 | 0.38022 | 0 |  |  |
| 19:21:38 | normal | 3.33341 | 0.00154 | 1.00000 | — | 57.66406 | 0.00404 | 0.36990 | 0.37678 | 0 |  |  |
| 19:22:09 | fault | 2.11116 | 0.17109 | 0.00000 | — | 57.82812 | 0.00348 | 0.36922 | 0.37489 | 0 |  |  |
| 19:22:39 | fault | 0.86669 | 0.97570 | 0.00000 | 0.23327 | 40.56641 | 0.00095 | 0.59551 | 0.41902 | 0 |  |  |
| 19:23:09 | fault | 0.86672 | 0.97571 | 0.00000 | 0.28891 | 40.54297 | 0.00130 | 0.59551 | 0.44843 | 0 |  |  |
| 19:23:40 | fault | 0.86671 | 0.97582 | 0.00000 | 0.26668 | 18.12500 | 0.00129 | 0.59551 | 0.46944 | 1 | memory_working_set_mb |  |
| 19:24:10 | fault | 0.86671 | 0.97580 | 0.00000 | 0.22223 | 18.10938 | 0.00133 | 0.59551 | 0.48520 | 2 | memory_working_set_mb | 202 |

## Kết quả

Cảnh báo trước lỗi: 0. Trong ca lỗi: 1. HTTP 202: 1.
Điểm tổng hợp quyết định cảnh báo. Chỉ số lệch nhất là độ lệch chuẩn hóa lớn nhất. Redis, HTTP 5xx và độ trễ chỉ dùng đối chiếu. Dấu — biểu thị thiếu dữ liệu.

### 2026-12-30T19:24:10+07:00 · fault · memory_working_set_mb

Độ trễ từ lúc gây lỗi: 151.3 giây. API: 202 {"thread_id":"alert-b6eb7e5b92d518776148c0a5","status":"accepted"}
Classifier: APP_DEPENDENCY_FAILURE (0.09553622443721141). Router: evidence_risk_ml_proxy → strong.
LLM: 15 lượt. Bước tiếp theo: [].
Chẩn đoán: {'category': 'APP_DEPENDENCY_FAILURE', 'target_deployment': 'shop-api', 'target_pod': 'shop-api-6867697fd5-zrspw', 'root_cause': 'shop-api cannot connect to the redis service (connection refused), causing request failures and low memory usage.', 'evidence': ['ERROR: redis PING failed: connection refused redis:6379 (timed out)', 'ERROR: redis INCR failed: connection refused redis:6379 (timed out)', 'ERROR: redis GET failed: connection refused redis:6379 (timed out)', '10.42.0.7 - "GET /api/health HTTP/1.1" 503 -', '10.42.0.7 - "POST /api/order HTTP/1.1" 500 -'], 'fixable_in_cluster': True, 'confidence': 0.95}
Đề xuất: None
Trạng thái cuối: {'node': 'escalate', 'title': 'Chuyển cho người xử lý', 'detail': "Không tìm được đề xuất hợp lệ. Lần cuối: proposal did not match the schema: 10 validation errors for Proposal\naction.literal['rollout_undo','patch_pod_template','rollout_restart','create_configmap']\n  Input should be 'rollout_undo', 'patch_pod_template', 'rollout_restart' or 'create_configmap' [type=literal_error, input_value='describe_deployment', input_type=str]\n    For further information visit https://errors.pydantic.dev/2.14/v/literal_error\naction.literal['escalate']\n  Input should be 'escalate' [type=literal_error, input_value='describe_deployment', input_type=str]\n    For further information visit https://errors.pydantic.dev/2.14/v/literal_error\ntool_args.PatchPodTemplateArgs.deployment\n  Field required [type=missing, input_value={'namespace': 'demo', 'name': 'shop-api'}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/missing\ntool_args.PatchPodTemplateArgs.patch\n  Field required [type=missing, input_value={'namespace': 'demo', 'name': 'shop-api'}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/missing\ntool_args.PatchPodTemplateArgs.name\n  Extra inputs are not permitted [type=extra_forbidden, input_value='shop-api', input_type=str]\n    For further information visit https://errors.pydantic.dev/2.14/v/extra_forbidden\ntool_args.RolloutUndoArgs.deployment\n  Field required [type=missing, input_value={'namespace': 'demo', 'name': 'shop-api'}, input_type=dict]\n    For further information visit https:", 'tool_name': None, 'duration_ms': None}

## Dữ liệu gốc

```json
{
  "calibration": {
    "adapted": {
      "cpu_usage_cores": {
        "mean": 0.005353,
        "scale": 0.001636,
        "n": 7
      },
      "memory_working_set_mb": {
        "mean": 57.660156,
        "scale": 2.883008,
        "n": 7
      },
      "memory_failure_rate": {
        "mean": 0.0,
        "scale": 1.0,
        "n": 7
      },
      "network_receive_bps": {
        "mean": 3381.462378,
        "scale": 1331.372932,
        "n": 7
      },
      "network_transmit_bps": {
        "mean": 4056.313919,
        "scale": 1602.086178,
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
        "mean": 2.714789,
        "scale": 0.887672,
        "n": 7
      }
    },
    "skipped": [],
    "history_rows": 7
  },
  "rows": [
    {
      "time": "2026-12-30T19:20:38+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.005352814466300096,
        "memory_working_set_mb": 57.66796875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 4131.194469199816,
        "network_transmit_bps": 4962.191795619649,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.333407409053535,
        "latency_avg": 0.0015190047397724508
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 3.333407409053535,
        "normal": 2.7148,
        "z_scaled": 0.7,
        "raw_score": 0.390332,
        "smoothed_score": 0.390332,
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
      "time": "2026-12-30T19:21:08+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.004432465043789278,
        "memory_working_set_mb": 57.6640625,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 4062.936075252111,
        "network_transmit_bps": 4886.811107030874,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.2668118583048136,
        "latency_avg": 0.0014939919323680231
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 3.2668118583048136,
        "normal": 2.7148,
        "z_scaled": 0.62,
        "raw_score": 0.370116,
        "smoothed_score": 0.380224,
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
      "time": "2026-12-30T19:21:38+07:00",
      "phase": "normal",
      "metrics": {
        "cpu_usage_cores": 0.004043593890617843,
        "memory_working_set_mb": 57.6640625,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 3461.838414437641,
        "network_transmit_bps": 4111.690012801232,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.333407409053535,
        "latency_avg": 0.0015375899335291856
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 0.004043593890617843,
        "normal": 0.0054,
        "z_scaled": -0.8,
        "raw_score": 0.369898,
        "smoothed_score": 0.376782,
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
      "time": "2026-12-30T19:22:09+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.0034753110326428117,
        "memory_working_set_mb": 57.828125,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 2504.991508500422,
        "network_transmit_bps": 2939.557347835961,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 2.1111580257339053,
        "latency_avg": 0.1710869118567128
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 0.0034753110326428117,
        "normal": 0.0054,
        "z_scaled": -1.15,
        "raw_score": 0.369219,
        "smoothed_score": 0.374891,
        "threshold": 0.454153,
        "window_filled": 4,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 0.0,
      "errors": null
    },
    {
      "time": "2026-12-30T19:22:39+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.0009513656728371388,
        "memory_working_set_mb": 40.56640625,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 401.0,
        "network_transmit_bps": 531.9,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.866685926353919,
        "latency_avg": 0.9757004516404078
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 40.56640625,
        "normal": 57.6602,
        "z_scaled": -5.93,
        "raw_score": 0.595512,
        "smoothed_score": 0.419015,
        "threshold": 0.454153,
        "window_filled": 5,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 0.0,
      "errors": 0.23327111111111112
    },
    {
      "time": "2026-12-30T19:23:09+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.0012991300224333819,
        "memory_working_set_mb": 40.54296875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 745.474383772256,
        "network_transmit_bps": 999.7272231314784,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.8667244482965532,
        "latency_avg": 0.975712100461421
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 40.54296875,
        "normal": 57.6602,
        "z_scaled": -5.94,
        "raw_score": 0.595512,
        "smoothed_score": 0.448432,
        "threshold": 0.454153,
        "window_filled": 6,
        "smoothing_window": 12
      },
      "feature": "",
      "streak": 0,
      "redis": 0.0,
      "errors": 0.2889081494321844
    },
    {
      "time": "2026-12-30T19:23:40+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.0012945078919833447,
        "memory_working_set_mb": 18.125,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 747.6247704133693,
        "network_transmit_bps": 988.7530894991044,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.8667051868971954,
        "latency_avg": 0.9758156785386605
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 18.125,
        "normal": 57.6602,
        "z_scaled": -13.71,
        "raw_score": 0.595512,
        "smoothed_score": 0.469443,
        "threshold": 0.454153,
        "window_filled": 7,
        "smoothing_window": 12
      },
      "feature": "memory_working_set_mb",
      "streak": 1,
      "redis": 0.0,
      "errors": 0.2666785190452909
    },
    {
      "time": "2026-12-30T19:24:10+07:00",
      "phase": "fault",
      "metrics": {
        "cpu_usage_cores": 0.0013265046623339952,
        "memory_working_set_mb": 18.109375,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 764.0569460559516,
        "network_transmit_bps": 1017.6068659410281,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.8667051868971954,
        "latency_avg": 0.9757980199229235
      },
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 18.109375,
        "normal": 57.6602,
        "z_scaled": -13.72,
        "raw_score": 0.595512,
        "smoothed_score": 0.485202,
        "threshold": 0.454153,
        "window_filled": 8,
        "smoothing_window": 12
      },
      "feature": "memory_working_set_mb",
      "streak": 2,
      "redis": 0.0,
      "errors": 0.2222320992044091,
      "alert": "202"
    }
  ],
  "alerts": [
    {
      "time": "2026-12-30T19:24:10+07:00",
      "phase": "fault",
      "metric": "memory_working_set_mb",
      "response": "202 {\"thread_id\":\"alert-b6eb7e5b92d518776148c0a5\",\"status\":\"accepted\"}",
      "delay": 151.3,
      "id": "alert-b6eb7e5b92d518776148c0a5"
    }
  ],
  "states": {
    "alert-b6eb7e5b92d518776148c0a5": {
      "classifier_label": "APP_DEPENDENCY_FAILURE",
      "classifier_confidence": 0.09553622443721141,
      "routing_method": "evidence_risk_ml_proxy",
      "routing_reason": null,
      "router_tier": "strong",
      "model_strong_probability": 0.9999995412828157,
      "usage_log": [
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1124,
          "output": 45
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1270,
          "output": 123
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1461,
          "output": 198
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1726,
          "output": 207
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 1827,
          "output": 240
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 3154,
          "output": 259
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 3320,
          "output": 397
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 3392,
          "output": 651
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 3527,
          "output": 328
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 3628,
          "output": 475
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 4476,
          "output": 651
        },
        {
          "node": "diagnose",
          "tier": "strong",
          "input": 4196,
          "output": 444
        },
        {
          "node": "propose",
          "tier": "strong",
          "input": 0,
          "output": 0
        },
        {
          "node": "propose",
          "tier": "strong",
          "input": 0,
          "output": 0
        },
        {
          "node": "propose",
          "tier": "strong",
          "input": 0,
          "output": 0
        }
      ],
      "diagnosis": {
        "category": "APP_DEPENDENCY_FAILURE",
        "target_deployment": "shop-api",
        "target_pod": "shop-api-6867697fd5-zrspw",
        "root_cause": "shop-api cannot connect to the redis service (connection refused), causing request failures and low memory usage.",
        "evidence": [
          "ERROR: redis PING failed: connection refused redis:6379 (timed out)",
          "ERROR: redis INCR failed: connection refused redis:6379 (timed out)",
          "ERROR: redis GET failed: connection refused redis:6379 (timed out)",
          "10.42.0.7 - \"GET /api/health HTTP/1.1\" 503 -",
          "10.42.0.7 - \"POST /api/order HTTP/1.1\" 500 -"
        ],
        "fixable_in_cluster": true,
        "confidence": 0.95
      },
      "proposal": null,
      "outcome": "escalated",
      "next": [],
      "last": {
        "node": "escalate",
        "title": "Chuyển cho người xử lý",
        "detail": "Không tìm được đề xuất hợp lệ. Lần cuối: proposal did not match the schema: 10 validation errors for Proposal\naction.literal['rollout_undo','patch_pod_template','rollout_restart','create_configmap']\n  Input should be 'rollout_undo', 'patch_pod_template', 'rollout_restart' or 'create_configmap' [type=literal_error, input_value='describe_deployment', input_type=str]\n    For further information visit https://errors.pydantic.dev/2.14/v/literal_error\naction.literal['escalate']\n  Input should be 'escalate' [type=literal_error, input_value='describe_deployment', input_type=str]\n    For further information visit https://errors.pydantic.dev/2.14/v/literal_error\ntool_args.PatchPodTemplateArgs.deployment\n  Field required [type=missing, input_value={'namespace': 'demo', 'name': 'shop-api'}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/missing\ntool_args.PatchPodTemplateArgs.patch\n  Field required [type=missing, input_value={'namespace': 'demo', 'name': 'shop-api'}, input_type=dict]\n    For further information visit https://errors.pydantic.dev/2.14/v/missing\ntool_args.PatchPodTemplateArgs.name\n  Extra inputs are not permitted [type=extra_forbidden, input_value='shop-api', input_type=str]\n    For further information visit https://errors.pydantic.dev/2.14/v/extra_forbidden\ntool_args.RolloutUndoArgs.deployment\n  Field required [type=missing, input_value={'namespace': 'demo', 'name': 'shop-api'}, input_type=dict]\n    For further information visit https:",
        "tool_name": null,
        "duration_ms": null
      }
    }
  },
  "errors": [],
  "events": [
    "2026-12-30T19:19:23+07:00"
  ]
}
```