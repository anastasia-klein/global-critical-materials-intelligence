with components as (
    select
        s.source_selection_key,
        s.material_key,
        'native_material_definition' as scope_kind,
        s.material_definition_key as scope_key,
        g.geography_key,
        s.scenario_key,
        s.reference_year,
        s.reference_year as base_year,
        s.reference_year as end_year,
        s.stage_key,
        'native_scope_output' as measure_basis,
        s.quantity_basis,
        s.denominator_scope,
        'supply_geographic_hhi' as component_name,
        'HHI_0_to_1' as component_unit,
        case when s.residual_share = 0 then s.hhi_lower end as component_value,
        s.hhi_lower as component_lower,
        s.hhi_upper as component_upper,
        case
            when s.metric_status = 'unavailable_invalid_panel' then 'unavailable'
            when s.residual_share > 0 then 'bounded' else 'available'
        end as availability,
        s.metric_status as availability_reason,
        s.evidence_class,
        s.snapshot_key as lineage_snapshot_key,
        'level_no_growth_comparison' as comparison_kind
    from {{ ref('mart_global_supply_concentration') }} as s
    cross join (
        select geography_key from {{ ref('dim_geography') }}
        where geography_id = 'WORLD'
    ) as g
    union all
    select
        d.source_selection_key,
        d.material_key,
        'annual_traded_product' as scope_kind,
        d.product_key as scope_key,
        d.reporter_key as geography_key,
        s.scenario_key,
        d.reference_year,
        d.reference_year as base_year,
        d.reference_year as end_year,
        cast(null as varchar) as stage_key,
        d.measure_basis,
        case when d.measure_basis = 'trade_value' then 'native_EUR' else 'traded_product_mass' end as quantity_basis,
        d.denominator_scope,
        'import_supplier_hhi' as component_name,
        'HHI_0_to_1' as component_unit,
        case when d.unallocated_amount = 0 then d.hhi_lower end as component_value,
        d.hhi_lower as component_lower,
        d.hhi_upper as component_upper,
        case
            when d.denominator_status != 'valid_source_denominator' then 'unavailable'
            when d.unallocated_amount > 0 then 'bounded' else 'available'
        end as availability,
        d.denominator_status as availability_reason,
        d.evidence_class,
        d.snapshot_key as lineage_snapshot_key,
        'level_no_growth_comparison' as comparison_kind
    from {{ ref('mart_country_material_dependency') }} as d
    cross join (
        select scenario_key from {{ ref('dim_scenario') }}
        where scenario_kind = 'not_applicable'
    ) as s
    union all
    select
        d.source_selection_key,
        d.material_key,
        'annual_traded_product' as scope_kind,
        d.product_key as scope_key,
        d.reporter_key as geography_key,
        s.scenario_key,
        d.reference_year,
        d.reference_year as base_year,
        d.reference_year as end_year,
        cast(null as varchar) as stage_key,
        'compatible_consumption' as measure_basis,
        'coherent_material_form' as quantity_basis,
        d.denominator_scope,
        'import_dependency' as component_name,
        'fraction' as component_unit,
        cast(null as double) as component_value,
        cast(null as double) as component_lower,
        cast(null as double) as component_upper,
        'unavailable' as availability,
        d.import_dependency_status as availability_reason,
        d.evidence_class,
        d.snapshot_key as lineage_snapshot_key,
        'level_no_growth_comparison' as comparison_kind
    from {{ ref('mart_country_material_dependency') }} as d
    cross join (
        select scenario_key from {{ ref('dim_scenario') }}
        where scenario_kind = 'not_applicable'
    ) as s
    where d.measure_basis = 'trade_value'
    union all
    select
        o.source_selection_key,
        o.material_key,
        'native_material_definition' as scope_kind,
        o.material_definition_key as scope_key,
        o.geography_key,
        o.scenario_key,
        o.reference_year,
        o.base_year,
        o.reference_year as end_year,
        o.stage_key,
        'native_scope_output' as measure_basis,
        o.quantity_basis,
        o.denominator_scope,
        case when o.series_kind = 'supply_panel_output' then 'supply_output_growth' else 'demand_growth' end as component_name,
        'fraction' as component_unit,
        o.growth_fraction as component_value,
        o.growth_fraction as component_lower,
        o.growth_fraction as component_upper,
        case when o.growth_status = 'available_native_scope_growth' then 'available' else 'unavailable' end as availability,
        o.growth_status as availability_reason,
        o.evidence_class,
        o.snapshot_key as lineage_snapshot_key,
        'growth_from_native_2025_baseline' as comparison_kind
    from {{ ref('mart_material_outlook') }} as o
    where o.series_kind in ('demand_reported_end_uses_sum', 'supply_panel_output') and o.reference_year > 2025
    union all
    select
        o.source_selection_key,
        o.material_key,
        'native_material_definition' as scope_kind,
        o.material_definition_key as scope_key,
        o.geography_key,
        o.scenario_key,
        o.reference_year,
        o.base_year,
        o.reference_year as end_year,
        o.stage_key,
        'native_scope_output' as measure_basis,
        o.quantity_basis,
        o.denominator_scope,
        case when o.series_kind = 'supply_panel_output' then 'capacity_growth' else 'physical_supply_demand_gap' end as component_name,
        case when o.series_kind = 'supply_panel_output' then 'fraction' else 'tonnes_native_scope_unverified_equivalent' end as component_unit,
        cast(null as double) as component_value,
        cast(null as double) as component_lower,
        cast(null as double) as component_upper,
        'unavailable' as availability,
        case when o.series_kind = 'supply_panel_output' then o.capacity_status else o.physical_gap_status end as availability_reason,
        o.evidence_class,
        o.snapshot_key as lineage_snapshot_key,
        'growth_from_native_2025_baseline' as comparison_kind
    from {{ ref('mart_material_outlook') }} as o
    where o.series_kind in ('demand_reported_end_uses_sum', 'supply_panel_output') and o.reference_year > 2025
    union all
    select
        c.source_selection_key,
        m.material_key,
        'native_material_definition' as scope_kind,
        m.material_definition_key as scope_key,
        g.geography_key,
        sc.scenario_key,
        cast(y.value as integer) as reference_year,
        cast(y.value as integer) as base_year,
        cast(y.value as integer) as end_year,
        st.stage_key,
        'native_scope_output' as measure_basis,
        m.quantity_basis,
        'captured_named_countries_plus_opaque_residual' as denominator_scope,
        'supply_geographic_hhi' as component_name,
        'HHI_0_to_1' as component_unit,
        cast(null as double) as component_value,
        cast(null as double) as component_lower,
        cast(null as double) as component_upper,
        'unavailable' as availability,
        'no_observations_returned_not_zero_output' as availability_reason,
        'no_source_observations' as evidence_class,
        s.snapshot_id as lineage_snapshot_key,
        'level_no_growth_comparison' as comparison_kind
    from {{ source('bronze', 'active_snapshots') }} as s
    cross join json_each(s.manifest, '$.request.contract.accepted.year') as y
    cross join json_each(s.manifest, '$.request.contract.accepted.flow') as f
    cross join json_each(s.manifest, '$.request.contract.accepted.scenario') as scenario
    join {{ ref('dim_material_definition') }} as m on m.native_material = s.manifest ->> '$.request.contract.equals.material'
    join {{ ref('dim_scenario') }} as sc
        on
            sc.edition = s.manifest ->> '$.request.contract.equals.mcm'
            and sc.case_name = s.manifest ->> '$.request.contract.equals.case'
            and sc.scenario_name = json_extract_string(scenario.value, '$')
    join {{ ref('dim_supply_chain_stage') }} as st on st.stage_name = json_extract_string(f.value, '$')
    cross join (
        select geography_key from {{ ref('dim_geography') }}
        where geography_id = 'WORLD'
    ) as g
    cross join {{ ref('int_analysis_context') }} as c
    where
        s.source = 'iea' and s.manifest ->> '$.request.contract.equals.category' = 'Material supply'
        and cast(s.manifest ->> '$.validation.observations' as integer) = 0
),

contracted as (
    select
        components.*,
        {{ sk([
            'comparison_kind',
            'base_year',
            'end_year',
            'stage_key',
            'measure_basis',
            'quantity_basis',
            'denominator_scope',
        ]) }} as comparison_contract_key
    from components
)

select
    {{ sk([
        'source_selection_key',
        'scope_kind',
        'scope_key',
        'geography_key',
        'scenario_key',
        'reference_year',
        'component_name',
        'comparison_contract_key',
        'lineage_snapshot_key',
    ]) }} as risk_component_key,
    source_selection_key,
    material_key,
    scope_kind,
    scope_key,
    geography_key,
    scenario_key,
    reference_year,
    base_year,
    end_year,
    stage_key,
    measure_basis,
    quantity_basis,
    denominator_scope,
    component_name,
    component_unit,
    component_value,
    component_lower,
    component_upper,
    availability,
    availability_reason,
    evidence_class,
    lineage_snapshot_key,
    comparison_kind,
    comparison_contract_key,
    cast(null as double) as composite_risk_score,
    'unweighted_components_no_composite_or_arbitrary_thresholds' as risk_policy
from contracted
