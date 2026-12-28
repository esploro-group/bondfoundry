# Data Integrations

This document details how BondFoundry connects to external and internal data sources so contributors can implement adapters without referencing other specs.

## Curve Providers

Curve ingestion uses a `CurveProvider` protocol so each vendor implementation can be swapped independently.

```python
class CurveProvider(Protocol):
    async def get_curve(self, date: date, currency: str) -> Optional[YieldCurve]: ...
    async def get_latest_curve(self, currency: str) -> Optional[YieldCurve]: ...
```

### Supported Sources

| Provider | Location | Currencies | Description |
|----------|----------|------------|-------------|
| ECB | `integrations/curve_providers.py` | EUR | European Central Bank AAA-rated government bond yields |
| Mock | `integrations/curve_providers.py` | Any | Synthetic upward-sloping curves for testing |
| Static CSV | `integrations/curve_providers.py` | Any | Load from `examples/data/demo_curves.csv` |
| OpenBB | `integrations/curve_providers.py` | USD, EUR | Government yield curves through `obb.fixedincome.government.yield_curve` (FRED, Federal Reserve, ECB); optional `openbb` package |

#### ECB Curve Provider

Downloads yield curves from the ECB Statistical Data Warehouse API. Supports standard tenors from 3M to 30Y.

```python
from bondfoundry.integrations import ECBCurveProvider

provider = ECBCurveProvider()
curve = await provider.get_curve(date(2024, 1, 15), "EUR")
```

**Limitations:**
- Only supports EUR currency
- Requires network access to data.ecb.europa.eu
- Data typically available after 17:00 CET

#### Mock Curve Provider

Generates synthetic yield curves with configurable parameters. Useful for testing and demos.

```python
from bondfoundry.integrations import MockCurveProvider

# Default curve (3% base rate, 20bp slope per year)
provider = MockCurveProvider()

# Custom parameters
provider = MockCurveProvider(
    base_rate=Decimal("0.05"),
    slope=Decimal("0.003"),
)

# Create scenario shifts
shifted = provider.with_parallel_shift(Decimal("100"))  # +100bp
steeper = provider.with_steepening(Decimal("0.001"))    # +10bp/year slope
```

#### Static CSV Provider

Loads curves from a CSV file. Format:

```csv
date,currency,term,rate,maturity_date
2024-12-16,EUR,1,0.0340,2025-12-16
2024-12-16,EUR,2,0.0355,2026-12-16
```

```python
from pathlib import Path
from bondfoundry.integrations import StaticCSVCurveProvider

provider = StaticCSVCurveProvider(Path("examples/data/demo_curves.csv"))
curve = await provider.get_curve(date(2024, 12, 16), "EUR")
```

### Market Data Service

The `MarketDataService` coordinates curve ingestion from providers to database:

```python
from bondfoundry.services import MarketDataService

service = MarketDataService(session, default_source="mock")

# Single curve ingestion
result = await service.ingest_curve("EUR", curve_date=date(2024, 1, 15))

# Batch ingestion (multiple currencies)
result = await service.ingest_batch(currencies=["EUR", "USD", "GBP"])

# Date range ingestion
result = await service.ingest_date_range("EUR", date(2024, 1, 1), date(2024, 1, 31))

# Check for stale curves
stale = await service.check_stale_curves(max_age_days=1)
```

### CLI Usage

The `scripts/ingest_curves.py` script provides command-line access:

```bash
# Ingest latest curves using mock provider
uv run python scripts/ingest_curves.py

# Ingest specific currencies
uv run python scripts/ingest_curves.py --currencies EUR USD

# Ingest from ECB (EUR only)
uv run python scripts/ingest_curves.py --source ecb --currencies EUR

# Ingest specific date
uv run python scripts/ingest_curves.py --date 2024-01-15

# Force update existing curves
uv run python scripts/ingest_curves.py --force

# Check for stale curves
uv run python scripts/ingest_curves.py --check-stale

# Auto-refresh stale curves
uv run python scripts/ingest_curves.py --check-stale --auto-refresh
```

### Background Workers

Dramatiq tasks enable scheduled curve ingestion:

```python
from bondfoundry.workers import ingest_curves_task, check_stale_curves_task

# Queue batch ingestion
ingest_curves_task.send(currencies=["EUR", "USD"], source="mock")

# Queue single curve
ingest_curve_task.send(currency="EUR", curve_date="2024-01-15")

# Check and auto-refresh stale curves
check_stale_curves_task.send(max_age_days=1, auto_refresh=True)
```

### Scheduling

For production deployments, schedule curve ingestion via:

1. **Cron job** calling `scripts/ingest_curves.py`
2. **Dramatiq periodic tasks** with APScheduler middleware
3. **External scheduler** (Kubernetes CronJob, Airflow, etc.)

Recommended schedule:
- ECB curves: Daily at 18:00 UTC (after ECB publication)
- Mock curves: On-demand or for testing environments

### Failure Handling

| Scenario | Behavior |
|----------|----------|
| Provider unavailable | Retry with exponential backoff (3 attempts) |
| Invalid data format | Log error, skip curve, continue batch |
| Database error | Transaction rollback, raise exception |
| Partial batch failure | Report success/failure counts |

The service preserves the most recent valid curve when ingestion fails, ensuring pricing operations can continue with cached data.

## Instrument Reference Data
Instrument metadata can originate from multiple formats, all normalized before persistence.

- **YAML/JSON Store:** `examples/data/demo_instruments.yaml` provides bootstrap data. A loader ingests files, validates them with Pydantic, and writes to Postgres.
- **CSV Importer:** Accepts exports from custodians or OMS systems. Endpoint `POST /instruments/bulk-upload` processes files asynchronously for large batches.
- **External APIs (future):** Interface ready for plugging Bloomberg/Refinitiv style services; configuration lives in `config.py`.

### Instrument Schema

| Field | Type | Description |
|-------|------|-------------|
| `isin` | string | ISIN identifier (required) |
| `issuer` | string | Issuer name (required) |
| `currency` | string | ISO currency code (required) |
| `instrument_type` | enum | `fixed`, `floating`, `zero_coupon`, `inflation_linked` |
| `coupon` | decimal | Annual coupon rate (for fixed bonds) |
| `frequency` | enum | `annual`, `semiannual`, `quarterly`, `monthly` |
| `day_count` | enum | Day count convention |
| `issue_date` | date | Issue date (required) |
| `maturity_date` | date | Maturity date (required) |
| `face_value` | decimal | Face value per unit (default: 100) |
| `reference_rate` | enum | For FRNs: `SOFR`, `EURIBOR`, `SONIA`, `ESTR`, `LIBOR` |
| `spread_bps` | decimal | For FRNs: spread in basis points |
| `inflation_index` | enum | For linkers: `CPI-U`, `HICP`, `RPI`, `CPI-UK` |
| `base_cpi` | decimal | For linkers: base CPI at issuance |
| `index_lag_months` | integer | For linkers: lag in months (typically 2-3) |
| `deflation_floor` | boolean | For linkers: protect principal (default: true) |
| `calendar` | string | Holiday calendar identifier (optional) |

### Floating Rate Note (FRN) Example

```json
{
  "isin": "FRN123456789",
  "issuer": "Example Bank",
  "currency": "USD",
  "instrument_type": "floating",
  "coupon": 0,
  "frequency": "quarterly",
  "day_count": "ACT/360",
  "issue_date": "2024-01-15",
  "maturity_date": "2029-01-15",
  "face_value": 100,
  "reference_rate": "SOFR",
  "spread_bps": 150
}
```

This FRN pays SOFR + 150 basis points quarterly.

### Inflation-Linked Bond Example

```json
{
  "isin": "US912810TH21",
  "issuer": "US Treasury",
  "currency": "USD",
  "instrument_type": "inflation_linked",
  "coupon": 1.0,
  "frequency": "semiannual",
  "day_count": "ACT/ACT",
  "issue_date": "2024-01-15",
  "maturity_date": "2034-01-15",
  "face_value": 100,
  "inflation_index": "CPI-U",
  "base_cpi": 280.0,
  "index_lag_months": 3,
  "deflation_floor": true
}
```

This TIPS pays 1% real coupon semi-annually. Both coupons and principal are adjusted by the index ratio (current CPI / base CPI). The deflation floor ensures principal never falls below face value.

## Trade Ingestion Channels
1. **REST API:** `POST /trades` ingests individual trades. Payload includes portfolio, ISIN, side, quantity, price, trade/settle dates.
2. **CSV Upload:** `POST /trades/upload-csv` accepts multi-trade files. Parsing pipeline handles headers, data normalization, and validation errors per row.
3. **Message Queue:** `messaging.redis_queue` (default) subscribes to trade events for low-latency ingestion. Interfaces allow swapping to Kafka/RabbitMQ by implementing `TradeEventConsumer`.

All ingestion paths converge on shared Pydantic validators and SQLAlchemy repositories, ensuring consistent persistence and auditing.

## Report Distribution
- **REST Retrieval:** `GET /reports/eod` and `GET /reports/{id}` return aggregated JSON for UI/notebooks.
- **File Export (planned):** Background worker can push CSV/XLSX summaries to object storage for downstream systems.

## OMS/EMS Integration

BondFoundry includes an Order Management System (OMS) adapter framework for integrating with external trading systems.

### Architecture

```python
from bondfoundry.integrations.oms import Order, OrderSide, OrderType, get_adapter

# Create an order
order = Order(
    instrument_id="US912828XG55",
    side=OrderSide.BUY,
    quantity=Decimal("1000000"),
    order_type=OrderType.LIMIT,
    price=Decimal("99.50"),
)

# Get adapter and submit
adapter = get_adapter("simulator")
await adapter.connect()
order_id = await adapter.submit_order(order)
```

### Supported Adapters

| Adapter | Location | Description |
|---------|----------|-------------|
| Simulator | `integrations/oms/simulator.py` | In-memory simulator for testing |
| REST | `integrations/oms/rest_adapter.py` | HTTP-based OMS integration |

### Simulator Adapter

The simulator provides a fully functional OMS for testing without external dependencies:

```python
from bondfoundry.integrations.oms import get_adapter, AdapterType

adapter = get_adapter(
    AdapterType.SIMULATOR,
    fill_probability=1.0,      # Always fill orders
    fill_latency_ms=100,       # Simulated latency
    reject_probability=0.0,    # Never reject
)

await adapter.connect()

# Submit order
order_id = await adapter.submit_order(order)

# Check status
order = await adapter.get_order(order_id)
print(f"Status: {order.status}")

# Cancel order
success = await adapter.cancel_order(order_id)

# Get positions
positions = await adapter.get_positions()
```

### REST Adapter

For HTTP-based OMS systems:

```python
adapter = get_adapter(
    AdapterType.REST,
    base_url="https://oms.broker.com/api/v1",
    api_key="your-api-key",
    timeout=30,
)

await adapter.connect()
order_id = await adapter.submit_order(order)
```

### Order Lifecycle

```
PENDING -> NEW -> PARTIALLY_FILLED -> FILLED
                        |
                        v
                   CANCELLED / REJECTED / EXPIRED
```

### Order Properties

| Field | Type | Description |
|-------|------|-------------|
| `id` | string | Unique order ID (auto-generated UUID) |
| `instrument_id` | string | ISIN or instrument identifier |
| `side` | enum | `buy` or `sell` |
| `quantity` | Decimal | Order quantity |
| `order_type` | enum | `market`, `limit`, `stop`, `stop_limit` |
| `price` | Decimal | Limit price (required for limit orders) |
| `time_in_force` | enum | `day`, `gtc`, `ioc`, `fok` |
| `status` | enum | Current order status |
| `filled_quantity` | Decimal | Quantity filled so far |
| `remaining_quantity` | Decimal | Quantity remaining (computed) |
| `signed_quantity` | Decimal | Positive for buy, negative for sell |

### Execution Reports

Orders generate execution reports for fills and status changes:

```python
from bondfoundry.integrations.oms import ExecutionReport

def handle_execution(report: ExecutionReport):
    print(f"Order {report.order_id}: {report.status}")
    if report.fill_price:
        print(f"Filled {report.filled_quantity} @ {report.fill_price}")

adapter.register_execution_handler(handle_execution)
```

### Custom Adapter Implementation

Implement the `OrderAdapter` protocol for custom OMS integration:

```python
from bondfoundry.integrations.oms.base import OrderAdapter, Order

class CustomOMSAdapter(OrderAdapter):
    async def connect(self) -> None:
        # Establish connection
        self._connected = True

    async def disconnect(self) -> None:
        # Close connection
        self._connected = False

    async def submit_order(self, order: Order) -> str:
        # Submit to external OMS
        response = await self.client.post("/orders", json=order.to_dict())
        return response["order_id"]

    async def cancel_order(self, order_id: str) -> bool:
        # Cancel via external OMS
        response = await self.client.delete(f"/orders/{order_id}")
        return response["success"]

    # Implement remaining abstract methods...
```

## Messaging Backends

BondFoundry supports multiple messaging backends for asynchronous communication.

### Supported Backends

| Backend | Location | Description |
|---------|----------|-------------|
| Redis | `messaging/redis_backend.py` | Default, uses Redis pub/sub and lists |
| Kafka | `messaging/kafka_backend.py` | Apache Kafka for high-throughput |
| SQS | `messaging/sqs_backend.py` | AWS Simple Queue Service |

### Usage

```python
from bondfoundry.messaging import get_messaging_backend

# Redis (default)
backend = get_messaging_backend("redis", redis_url="redis://localhost:6379")

# Kafka
backend = get_messaging_backend(
    "kafka",
    bootstrap_servers="localhost:9092",
    group_id="bondfoundry-workers",
)

# AWS SQS
backend = get_messaging_backend(
    "sqs",
    region_name="us-east-1",
    queue_url="https://sqs.us-east-1.amazonaws.com/123456789/bondfoundry",
)
```

### Publishing Messages

```python
await backend.connect()

# Publish to topic/queue
await backend.publish("trades", {"isin": "US912828XG55", "quantity": 1000})

# Subscribe to messages
async for message in backend.subscribe("trades"):
    process_trade(message)
```

## Sample Data
Located under `examples/data/`:
- `demo_instruments.yaml`
- `demo_trades.csv`
- `demo_curves.csv`

Use these to bootstrap local environments or unit tests without external dependencies.
