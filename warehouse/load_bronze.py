"""Transactional, version-preserving load of one complete accepted capture run into DuckDB."""
import argparse
from datetime import datetime
from pathlib import Path
from ingestion.audit import audit
from ingestion.common import digest, dumps, loads, stable_id, utc_now
from ingestion.plan import build_plan
from ingestion.pipeline import VALIDATORS


def load_bronze(data_root, database, config, run_id=None):
    import duckdb
    root, database = Path(data_root).resolve(), Path(database).resolve()
    run_path = root/'runs'/f'{run_id}.json' if run_id else root/loads((root/'latest_run.json').read_bytes())['run_path']
    result = audit(root,run_path)
    if result['status'] != 'passed':
        raise ValueError(f'Source audit failed: {result["issues"]}')
    run = loads(run_path.read_bytes())
    current_specs = {stable_id({'source':spec['source'],'url':spec['url']}):spec for spec in build_plan(Path(config))}
    expected = set(current_specs)
    selected = {item['request_id'] for item in run['slices']}
    if selected != expected or len(run['slices']) != len(expected):
        raise ValueError('Warehouse selection requires one complete approved plan; consolidate partial refreshes with a full offline replay first')
    if run['rejected'] or run['transport_failed']:
        raise ValueError('A failed acquisition cannot be selected')
    for item in run['slices']:
        manifest=loads((root/item['manifest_path']).read_bytes())
        raw=(root/manifest['object_path']).read_bytes()
        VALIDATORS[item['source']](loads(raw),current_specs[item['request_id']])
    database.parent.mkdir(parents=True,exist_ok=True)
    connection=duckdb.connect(str(database))
    try:
        connection.execute('BEGIN TRANSACTION')
        connection.execute('CREATE SCHEMA IF NOT EXISTS bronze')
        connection.execute(
            """
            create table if not exists bronze.records (
                record_id varchar primary key,
                source varchar not null,
                request_id varchar not null,
                snapshot_id varchar not null,
                source_locator varchar not null,
                payload_sha256 varchar not null,
                source_object_path varchar not null,
                ingested_at_utc timestamptz not null,
                source_record json not null
            )
            """
        )
        connection.execute(
            """
            create table if not exists bronze.snapshots (
                snapshot_id varchar primary key,
                source varchar not null,
                request_id varchar not null,
                payload_sha256 varchar not null,
                source_release varchar not null,
                source_release_timestamp timestamptz,
                first_retrieved_at_utc timestamptz not null,
                manifest json not null
            )
            """
        )
        connection.execute(
            """
            create table if not exists bronze.runs (
                run_id varchar primary key,
                acquisition_started_at_utc timestamptz not null,
                checked_at_utc timestamptz not null,
                run_metadata json not null
            )
            """
        )
        connection.execute(
            """
            create table if not exists bronze.run_snapshots (
                run_id varchar not null,
                snapshot_id varchar not null,
                primary key (run_id, snapshot_id)
            )
            """
        )
        connection.execute(
            """
            create table if not exists bronze.selection (
                singleton boolean primary key check (singleton),
                run_id varchar not null
            )
            """
        )
        connection.execute(
            """
            insert into bronze.runs
            values (?, ?, ?, ?)
            on conflict do nothing
            """,
            [run['run_id'], run['started_at_utc'], utc_now(), dumps(run)],
        )
        record_count=0
        for item in run['slices']:
            manifest=loads((root/item['manifest_path']).read_bytes())
            released_at = item['source_release'] if item['source']=='comext' else None
            connection.execute(
                """
                insert into bronze.snapshots
                values (?, ?, ?, ?, ?, ?, ?, ?)
                on conflict do nothing
                """,
                [
                    manifest['snapshot_id'],
                    item['source'],
                    manifest['request_id'],
                    manifest['payload_sha256'],
                    item['source_release'],
                    released_at,
                    manifest['first_retrieved_at_utc'],
                    dumps(manifest),
                ],
            )
            connection.execute(
                """
                insert into bronze.run_snapshots
                values (?, ?)
                on conflict do nothing
                """,
                [run['run_id'], manifest['snapshot_id']],
            )
            rows=[]
            for line in (root/item['bronze_path']).read_text().splitlines():
                record=loads(line)
                existing = connection.execute(
                    """
                    select
                        source_record,
                        source,
                        request_id,
                        snapshot_id,
                        source_locator,
                        payload_sha256,
                        source_object_path,
                        ingested_at_utc
                    from bronze.records
                    where record_id = ?
                    """,
                    [record['record_id']],
                ).fetchone()
                expected_metadata=tuple(record[key] for key in ['source','request_id','snapshot_id','source_locator','payload_sha256','source_object_path'])
                if existing and (loads(existing[0])!=record['source_record'] or tuple(existing[1:7])!=expected_metadata or existing[7]!=datetime.fromisoformat(record['ingested_at_utc'])):
                    raise ValueError('Immutable Bronze record conflicts with existing warehouse content')
                rows.append([record[key] for key in ['record_id','source','request_id','snapshot_id','source_locator',
                                                     'payload_sha256','source_object_path','ingested_at_utc']]+[dumps(record['source_record'])])
            if rows:
                connection.executemany(
                    """
                    insert into bronze.records
                    values (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    on conflict do nothing
                    """,
                    rows,
                )
            record_count+=len(rows)
        loaded = connection.execute(
            """
            select count(*)
            from bronze.records as r
            join bronze.run_snapshots as s using (snapshot_id)
            where s.run_id = ?
            """,
            [run['run_id']],
        ).fetchone()[0]
        if loaded!=run['observations'] or loaded!=record_count:
            raise ValueError('Selected snapshot record count does not reconcile')
        connection.execute(
            """
            insert into bronze.selection
            values (true, ?)
            on conflict (singleton) do update set run_id = excluded.run_id
            """,
            [run['run_id']],
        )
        connection.execute(
            """
            create or replace view bronze.active_snapshots as
            select
                s.*,
                sel.run_id
            from bronze.snapshots as s
            join bronze.run_snapshots as rs using (snapshot_id)
            join bronze.selection as sel
                on rs.run_id = sel.run_id
            """
        )
        connection.execute(
            """
            create or replace view bronze.active_records as
            select
                r.*,
                s.source_release,
                s.source_release_timestamp
            from bronze.records as r
            join bronze.active_snapshots as s using (snapshot_id)
            """
        )
        for source,name in [('iea','iea_records'),('comext','comext_cells')]:
            connection.execute(
                f"""
                create or replace view bronze.{name} as
                select
                    r.*,
                    (
                        select min(first_retrieved_at_utc)
                        from bronze.active_snapshots
                        where source = '{source}'
                    ) as oldest_selected_source_ingestion_at
                from bronze.active_records as r
                where r.source = '{source}'
                """
            )
        connection.execute('COMMIT')
        return {'status':'passed','selected_run_id':run['run_id'],'records':loaded,'snapshots':len(run['slices']),
                'database_name':database.name,'source_audit':result}
    except Exception:
        connection.execute('ROLLBACK')
        raise
    finally:
        connection.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root',type=Path,required=True)
    parser.add_argument('--database',type=Path,required=True)
    parser.add_argument('--config',type=Path,default=Path('config/sources.json'))
    parser.add_argument('--run-id')
    parser.add_argument('--report',type=Path)
    args=parser.parse_args()
    result=load_bronze(args.data_root,args.database,args.config,args.run_id)
    if args.report:
        args.report.parent.mkdir(parents=True,exist_ok=True)
        args.report.write_text(dumps(result)+'\n')
    print(dumps({key:value for key,value in result.items() if key!='source_audit'}))
