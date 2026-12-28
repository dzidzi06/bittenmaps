# Transfer data coverage

- Primary source: TaoSwap v2 extrinsics.
- TAO relations: collected from the network-wide recent transfer feed, capped at 10,000 indexed extrinsics per run.
- Alpha relations: queried separately for each subnet over an approximately 90-day block window.
- If a subnet-scoped result exceeds the 10,000-row offset window, the collector splits the block range recursively and fetches each segment.
- The map builds clusters from Alpha relations only. TAO relations remain available as a separate visual layer.
- Coverage is limited to the observed/indexed window; it is not represented as complete from chain genesis.
