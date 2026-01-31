# Notice Adapter Contract

This contract defines the `INoticeAdapter` interface used to transform a canonical DMCA notice into a
provider-specific submission payload. Adapters must be deterministic and auditable.

## Interface

- `can_handle(provider: ServiceProvider, method: str) -> bool`
- `validate(notice: DMCANotice, provider: ServiceProvider) -> ValidationReport`
- `transform(notice: DMCANotice, provider: ServiceProvider) -> AdapterResult`
- `submit(payload: AdapterResult) -> AdapterResult`

## Transformation Logs

Adapters must emit transformation logs that capture input hashes, output hashes, and any
field mapping decisions. These logs must be appended via `audit_logger.append_event`.

## Versioning

Adapters must declare a stable `adapter_id` and `adapter_version`. Version bumps are required
for any behavior change that could alter output payloads.

## Safety Gates

- No adapter may submit unless the notice is approved by an attorney and evidence is locked.
- Provider routing must be confirmed before transformation.
- Once a notice is in state `sent`, it is immutable and adapters must reject any further changes.

TODO: Extend with provider-specific validation requirements and canonical payload schemas.
