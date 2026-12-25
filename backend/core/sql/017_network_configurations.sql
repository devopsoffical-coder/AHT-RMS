CREATE TABLE IF NOT EXISTS network_configurations (
  id SMALLINT PRIMARY KEY CHECK (id = 1),
  allowed_hosts JSONB NOT NULL DEFAULT '[]'::JSONB,
  trusted_origins JSONB NOT NULL DEFAULT '[]'::JSONB,
  public_base_url VARCHAR(300) NOT NULL DEFAULT '',
  updated_by_id BIGINT NULL REFERENCES auth_user(id) ON DELETE SET NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT ck_network_config_hosts_array CHECK (jsonb_typeof(allowed_hosts) = 'array'),
  CONSTRAINT ck_network_config_origins_array CHECK (jsonb_typeof(trusted_origins) = 'array')
);

INSERT INTO network_configurations (id)
VALUES (1)
ON CONFLICT (id) DO NOTHING;
