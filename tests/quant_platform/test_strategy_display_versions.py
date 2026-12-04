"""Strategy labels use s while registry identities and model versions stay intact."""

import hashlib
from pathlib import Path

import pytest

from quant_platform.research import ResearchCatalog
from tests.quant_platform.catalog_contract import assert_current_registry_contract
from tests.quant_platform.test_strategy_columns import setup
from tests.quant_platform.test_strategy_groups import setup_group


@pytest.mark.parametrize('kind,declared,accepted', [
    ('strategy', 's5', True), ('strategy', 'v5', True),
    ('strategy', 's4', False), ('strategy', 's5 draft', False),
    ('model', 's5', False), ('model', 'v5', True),
])
def test_historical_baseline_version_accepts_only_matching_strategy_alias(tmp_path, kind, declared, accepted):
    from tests.quant_platform.test_directory_catalog import manifest
    from tests.quant_platform.test_research import catalog, model_doc, row, strategy_doc
    version_field = 'bt_version' if kind == 'strategy' else 'baseline_version'
    baseline = row('control/v5', kind, **{version_field: 'v5'})
    trial = row('trial/candidate', kind, baseline_ref=baseline['exp_id'], **{version_field: ''})
    document = strategy_doc if kind == 'strategy' else model_doc
    c = catalog(tmp_path, [baseline, trial], [document(), document()])
    manifest(tmp_path, baseline['exp_id'], kind=kind)
    manifest(tmp_path, trial['exp_id'], kind=kind,
             comparison_baseline={'ref': baseline['exp_id'], 'version': declared})
    before_registry = c.registry.read_bytes()
    before_source = (tmp_path / baseline['eval_output']).read_bytes()
    snapshot = c.snapshot()
    record = next(r for r in snapshot['records'] if r['id'] == trial['exp_id'])
    control = record['core_results']['records'][0]
    metric = 'annualized_return' if kind == 'strategy' else 'net_ann'
    if accepted:
        assert not record['warnings']
        assert control['metrics'][metric] == (.26 if kind == 'strategy' else .31)
        assert record['comparison_baseline']['version'] == 'v5'
        assert next(r for r in snapshot['records'] if r['id'] == baseline['exp_id'])['version'] == 'v5'
    else:
        assert any('历史对照版本与引用不符' in warning for warning in record['warnings'])
        assert control['metrics'][metric] is None
    assert c.registry.read_bytes() == before_registry
    assert (tmp_path / baseline['eval_output']).read_bytes() == before_source


def test_catalog_adds_strategy_display_version_without_changing_model_or_raw_version(tmp_path):
    c, strategy = setup(tmp_path)
    before_registry = c.registry.read_bytes()
    source = tmp_path / strategy['eval_output']
    before_source = source.read_bytes()
    snapshot = c.snapshot()
    benchmark = next(r for r in snapshot['benchmarks'] if r['id'] == strategy['exp_id'])
    assert benchmark['version'] == 'v5' and benchmark.get('display_version') == 's5'
    assert benchmark['model_summary']['version'] == 'v2'
    assert next(r for r in snapshot['benchmarks'] if r['kind'] == 'model' and r['version'] == 'v2').get('display_version', 'v2') == 'v2'
    assert c.registry.read_bytes() == before_registry and source.read_bytes() == before_source


@pytest.mark.parametrize('kind,track', [('strategy', 'csi1000'), ('model', 'all_a')])
def test_strategy_alias_never_changes_other_version_namespaces(kind, track):
    from quant_platform.research import _baseline_version_matches
    record = {'kind': kind, 'track': track}
    assert not _baseline_version_matches(record, 's5', 'v5')
    assert _baseline_version_matches(record, 'v5', 'v5')


def test_group_baseline_and_core_rows_gain_display_versions_without_rewriting_them(tmp_path):
    c, _, _ = setup_group(tmp_path)
    snapshot = c.snapshot()
    group = snapshot['experiment_records'][0]
    assert group['version'] == '' and group.get('display_version') == ''
    baseline = group['comparison_baseline']
    assert baseline['version'] == 'v2' and baseline.get('display_version') == 's2'
    control = group['core_results']['records'][0]
    assert control['version'] == 'v2' and control.get('display_version') == 's2'
    assert group['model_summary']['ref'] == 'model/v2'


@pytest.mark.parametrize('value,kind,track,expected', [
    ('v5', 'strategy', 'all_a', 's5'), ('BT v3', 'strategy', 'all_a', 's3'),
    ('s2', 'strategy', 'all_a', 's2'), ('v1.1', 'strategy', 'all_a', 's1.1'),
    ('v2', 'model', 'all_a', 'v2'), ('v1.0', 'strategy', 'csi1000', 'v1.0'),
    ('B4-S', 'strategy', 'csi1000', 'B4-S'), ('BT v5 draft', 'strategy', 'all_a', 'BT v5 draft'),
    ('model-v2', 'strategy', 'all_a', 'model-v2'), ('', 'strategy', 'all_a', ''),
])
def test_shared_strategy_label_only_converts_declared_whole_all_a_versions(value, kind, track, expected):
    from backtest.scripts.report.research_labels import strategy_display_version
    assert strategy_display_version(value, kind=kind, track=track) == expected


def test_real_current_strategy_and_benchmark_metrics_keep_their_original_versions():
    root = Path(__file__).resolve().parents[2]
    registry = root / 'backtest/experiments/registry.jsonl'
    before = hashlib.sha256(registry.read_bytes()).hexdigest()
    snapshot = ResearchCatalog(root).snapshot()
    assert_current_registry_contract(root, snapshot)
    current_model = next(r for r in snapshot['benchmarks'] if r['kind'] == 'model' and r['current'])
    current_strategy = next(r for r in snapshot['benchmarks'] if r['kind'] == 'strategy' and r['current'])
    assert current_model['id'] == 'training-target/h20-quantile10-p50-v5'
    assert current_model['version'] == 'v5'
    assert current_strategy['version'] == 'v7' and current_strategy.get('display_version') == 's7'
    assert current_strategy['id'] == 'baseline/phase-m-v1-bt-v7'
    assert current_strategy['model_summary']['version'] == 'v5'
    assert {'s1', 's2', 's3', 's4', 's5', 's6', 's7'} <= {r.get('display_version') for r in snapshot['benchmarks'] if r['kind'] == 'strategy'}
    assert hashlib.sha256(registry.read_bytes()).hexdigest() == before


def test_display_names_convert_explicit_strategy_labels_and_keep_raw_text(tmp_path):
    from tests.quant_platform.test_strategy_columns import update
    c, strategy = setup(tmp_path)
    update(tmp_path, strategy['exp_id'], title='BT v5 · v2模型',
           analysis={'conclusion': 'BT v5对照v2模型，维持原指标'})
    record = next(r for r in c.snapshot()['records'] if r['id'] == strategy['exp_id'])
    assert record['name'] == 'BT v5 · v2模型'
    assert record.get('display_name') == 's5 · v2模型'
    assert record['analysis']['conclusion'] == 'BT v5对照v2模型，维持原指标'


@pytest.mark.parametrize('value,kind,track,expected', [
    ('模型v2，对照BT v5，原模型v4。', 'strategy', 'all_a', '模型v2，对照s5，原模型v4。'),
    ('BT v3与BT v4对照', 'strategy', 'all_a', 's3与s4对照'),
    ('BT v1.0', 'strategy', 'csi1000', 'BT v1.0'),
    ('模型v2，对照BT v5', 'model', 'all_a', '模型v2，对照BT v5'),
    ('s5对应v2模型', 'strategy', 'all_a', 's5对应v2模型'),
])
def test_shared_strategy_reference_text_never_relabels_bare_model_versions(value, kind, track, expected):
    from backtest.scripts.report.research_labels import strategy_reference_text
    assert strategy_reference_text(value, kind=kind, track=track) == expected
