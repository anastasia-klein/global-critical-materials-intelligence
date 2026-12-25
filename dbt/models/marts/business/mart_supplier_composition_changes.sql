with imports as (
    select
        snapshot_key,
        measure_basis,
        partner_key,
        partner_share,
        measure_value,
        partner_share_key
    from {{ ref('mart_trade_partner_shares') }}
    where flow_name = 'Import'
),

pairs as (
    select
        base.product_code,
        base.reporter_key,
        base.measure_basis,
        base.reference_year as base_year,
        end_observation.reference_year as end_year,
        base.product_key as base_product_key,
        end_observation.product_key as end_product_key,
        base.snapshot_key as base_snapshot_key,
        end_observation.snapshot_key as end_snapshot_key,
        base.source_selection_key,
        base.reference_total as base_reference_total,
        end_observation.reference_total as end_reference_total
    from {{ ref('mart_country_material_dependency') }} as base
    join {{ ref('mart_country_material_dependency') }} as end_observation
        on base.product_code = end_observation.product_code
        and base.reporter_key = end_observation.reporter_key
        and base.measure_basis = end_observation.measure_basis
        and end_observation.reference_year = base.reference_year + 1
        and base.source_selection_key = end_observation.source_selection_key
),

partners as (
    select
        pair.*,
        supplier.partner_key
    from pairs as pair
    join imports as supplier
        on supplier.snapshot_key = pair.base_snapshot_key
        and supplier.measure_basis = pair.measure_basis
    union
    select
        pair.*,
        supplier.partner_key
    from pairs as pair
    join imports as supplier
        on supplier.snapshot_key = pair.end_snapshot_key
        and supplier.measure_basis = pair.measure_basis
)

select
    {{ sk([
        'pair.source_selection_key',
        'pair.reporter_key',
        'pair.base_product_key',
        'pair.end_product_key',
        'pair.partner_key',
        'pair.measure_basis',
        'pair.base_snapshot_key',
        'pair.end_snapshot_key',
    ]) }} as composition_change_key,
    pair.product_code,
    pair.reporter_key,
    pair.measure_basis,
    pair.base_year,
    pair.end_year,
    pair.base_product_key,
    pair.end_product_key,
    pair.base_snapshot_key,
    pair.end_snapshot_key,
    pair.source_selection_key,
    pair.base_reference_total,
    pair.end_reference_total,
    pair.partner_key,
    base.partner_share as base_share,
    end_observation.partner_share as end_share,
    base.measure_value as base_amount,
    end_observation.measure_value as end_amount,
    case
        when base.partner_share is not null and end_observation.partner_share is not null
            then (end_observation.partner_share - base.partner_share) * 100
    end as conditional_share_change_pp,
    case
        when base.partner_share_key is null then 'end_only_reported'
        when end_observation.partner_share_key is null then 'base_only_reported' else 'both_reported'
    end as presence_pattern,
    'same_CN8_code_continuity_unverified_no_absent_partner_zero' as comparison_status,
    cast(null as double) as verified_share_change_pp,
    'not_established_query_presence_is_not_market_entry_exit' as entry_exit_status
from partners as pair
left join imports as base
    on base.snapshot_key = pair.base_snapshot_key
    and base.partner_key = pair.partner_key
    and base.measure_basis = pair.measure_basis
left join imports as end_observation
    on end_observation.snapshot_key = pair.end_snapshot_key
    and end_observation.partner_key = pair.partner_key
    and end_observation.measure_basis = pair.measure_basis
