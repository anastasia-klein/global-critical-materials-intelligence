"""Build the public, dependency-free browser snapshot from verified Power BI inputs."""

import argparse
import csv
import json
from pathlib import Path

from verify_report_inputs import verify

ROOT = Path(__file__).resolve().parents[1]
COLUMNS = {
    'Materials': 'Family Symbol MaterialName AtomicNumber Category CategoryColor SortOrder',
    'Definitions': 'DefinitionKey Material Family DefinitionScope QuantityBasis',
    'Products': 'ProductCode ProductShort DefinitionScope Family',
    'Reporters': 'ReporterKey ReporterLabel ReporterCode TradeScope',
    'Supply': 'DefinitionKey Year Stage Country EntityType QuantityTonnes Share PanelTonnes DisplayLatitude DisplayLongitude',
    'Concentration': 'DefinitionKey Year Stage HHILower HHIUpper Top3Lower Top3Upper ResidualShare MetricStatus',
    'Trade': 'ProductCode ReporterKey Year Basis Imports Exports Balance',
    'Exposure': 'ProductCode ReporterKey Year Basis HHILower HHIUpper TopSupplierLower TopSupplierUpper DenominatorStatus',
    'Sensitivity': 'ProductCode ReporterKey Year ValueHHILower ValueHHIUpper MassHHILower MassHHIUpper',
    'Outlook': 'DefinitionKey Year Stage ScenarioShort SeriesKind EndUse QuantityTonnes Growth CAGR',
    'PartnerDisplay': 'PartnerDisplay SortOrder',
    'EndUses': 'EndUse SortOrder',
}


PARTNER_GROUP_COLUMNS = (
    'ProductCode',
    'ReporterKey',
    'Year',
    'Basis',
    'Flow',
    'PartnerDisplay',
)


def parse_value(value, column_type):
    if value == '':
        return None
    if column_type in ('INTEGER', 'BIGINT'):
        return int(value)
    if column_type in ('DOUBLE', 'FLOAT') or column_type.startswith('DECIMAL'):
        return float(value)
    return value


def read_table(data_directory, table_name, spec):
    column_types = {column['name']: column['duckdb_type'] for column in spec['columns']}
    with (data_directory / f'{table_name}.csv').open(
        encoding='utf-8', newline=''
    ) as stream:
        return [
            {
                name: parse_value(value, column_types[name])
                for name, value in row.items()
            }
            for row in csv.DictReader(stream)
        ]


def group_partners(rows):
    # Match the Power BI chart's grouping and SUM/null semantics.
    groups = {}
    for row in rows:
        key = tuple(row[column] for column in PARTNER_GROUP_COLUMNS)
        totals = groups.setdefault(key, {'Amount': None, 'Share': None})
        for column in ('Amount', 'Share'):
            if row[column] is not None:
                totals[column] = (totals[column] or 0) + row[column]
    return [
        dict(zip(PARTNER_GROUP_COLUMNS, key), **totals)
        for key, totals in sorted(groups.items())
    ]


def build(output):
    source = ROOT / 'dashboards/powerbi'
    verify(source)
    data_directory = source / 'data'
    manifest = json.loads((data_directory / 'export_manifest.json').read_text())
    specs = manifest['tables']
    tables = {}
    for name, columns in COLUMNS.items():
        fields = columns.split()
        rows = read_table(data_directory, name, specs[name])
        tables[name] = [{field: row[field] for field in fields} for row in rows]
    tables['Partners'] = group_partners(
        read_table(data_directory, 'Partners', specs['Partners'])
    )
    data = {
        'meta': {
            'selection': manifest['source_selection_key'],
            'capture': manifest['source_capture_label'],
            'sourceCaptures': manifest['source_captures'],
            'sourceHashes': {
                t: manifest['tables'][t]['sha256'] for t in [*COLUMNS, 'Partners']
            },
            'attribution': 'IEA (2026), Critical Minerals Dataset, GCMO2026, CC BY 4.0. Eurostat DS-045409, reuse with attribution. Derived analysis by Anastasia Klein; not endorsed by IEA or Eurostat.',
        },
        'tables': tables,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / 'snapshot.json').write_text(
        json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        + '\n'
    )
    geo = json.loads((ROOT / 'dashboards/assets/ne_world_110m.geojson').read_text())
    # Only public-domain geographic display geometry; discard unrelated source attributes.
    world = {
        'type': 'FeatureCollection',
        'features': [
            {
                'type': 'Feature',
                'properties': {
                    'name': f['properties'].get(
                        'NAME_EN', f['properties'].get('NAME', '')
                    )
                },
                'geometry': f['geometry'],
            }
            for f in geo['features']
            if f['properties'].get('ISO_A3_EH') != 'ATA'
        ],
    }
    (output / 'world.json').write_text(
        json.dumps(world, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        + '\n'
    )
    return {
        'selection': data['meta']['selection'],
        'tables': {k: len(v) for k, v in tables.items()},
        'snapshot_bytes': (output / 'snapshot.json').stat().st_size,
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'web/data')
    args = parser.parse_args()
    print(json.dumps(build(args.output)))
