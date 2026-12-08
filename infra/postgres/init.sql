-- Chạy một lần khi Postgres khởi tạo volume lần đầu.
-- DB "agent" do POSTGRES_DB tạo; tạo thêm DB riêng cho LiteLLM (lưu log chi phí, key, budget).
CREATE DATABASE litellm;
