# Deterministic demand pricing

Add opt-in demand pricing (surge_enabled defaults false). When enabled, count currently requested trips created within the last five minutes with pickup within 5 km, divided by eligible online drivers within 5 km of the new pickup. Ratio <=1 gives 1x, >1 through 2 gives 1.5x, >2 gives 2x; zero supply gives 2x. Multipliers are configurable within [1,2], nondecreasing, with fixed ratio boundaries 1 and 2. Disabled pricing uses 1x. Preserve accepted quote prices.

## Public interfaces

- `pricing configuration`
- `POST /quotes`
- `quote price components`

## Acceptance criteria

1. **Surge quote:** Given: Demand/supply ratio is 1.5 with fixed fixtures. When: Create a new quote. Expected: Apply multiplier 1.5 to the default pre-surge fare, half-up cents, and expose the pinned multiplier/components.
2. **Bad policy:** Given: Multiplier settings are negative or tier boundaries invalid. When: Load pricing configuration. Expected: Reject the policy before activation; never create a quote using partially updated tiers.
3. **Demand boundaries:** Given: Demand timestamps lie exactly five minutes ago and ratios equal 1 or 2. When: Quote at a fixed instant. Expected: Include the lower time boundary; use 1x at ratio 1 and 1.5x at ratio 2; enforce maximum 2x.
4. **Price history:** Given: A quoted/booked trip predates a demand spike. When: Read or complete it after the spike. Expected: Keep its original price/multiplier; only new quotes use new demand conditions.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
