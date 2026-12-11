from backup_desk.metrics import TransferMetrics, clean_metrics, estimate, inventory_only
from backup_desk.presentation import rate_text, total_eta_text, folder_rows


def test_rates_distinguish_write_and_read_and_resume_offset():
    m=TransferMetrics();m.observe('a','Copiando',1000,10,10,1000)
    assert not m.rates
    m.observe('a','Copiando',1100,11,10,1000)
    m.observe('b','Verificando temporal NAS',200,13,12,0)
    assert m.rates['write']['last']==100 and m.rates['read']['last']==200
    d={'rates':m.rates,'scan_time':1,'bytes':1000,'verified':0,'current':{'phase':'Verificando temporal NAS','total':400,'bytes':200,'speed':200}}
    assert estimate(d)==6+4
    assert 'última' in rate_text(d,'write') and 'última' not in rate_text(d,'read')
    assert 'última' in total_eta_text({**d,'stale':True,'estimated_seconds':10})


def test_invalid_metrics_and_partial_inventory():
    assert clean_metrics({'write':{'rate':float('nan'),'last':1,'time':1}})=={}
    d={'backups':[{'rel':'a'}],'rows':[]}
    assert not inventory_only(d)
    assert not inventory_only({**d,'source_inventory_complete':True,'rows_truncated':True})
    assert inventory_only({**d,'source_inventory_complete':True})==d['backups']


def test_nas_only_folder_hierarchy():
    d={'source_inventory_complete':True,'groups':[],'rows':[],'backups':[{'rel':'A/B/C/clip'}]}
    rows=folder_rows(d)
    assert [g['path'] for g in rows]==['A','A/B','A/B/C']
    assert all(g['nas_only']==1 and g['bytes']==0 for g in rows)


def test_legacy_flat_groups_reconstructed_without_double_counting():
    d={'groups':[{'path':'A','bytes':1,'verified':1,'files':1,'done':1},{'path':'A/B','bytes':2,'verified':0,'files':1,'done':0}],
       'rows':[{'rel':'A/file','size':1,'state':'Verificado'},{'rel':'A/B/C/file','size':2,'state':'Pendiente'}]}
    g={r['path']:r for r in folder_rows(d)}
    assert g['A']['bytes']==3 and g['A']['verified']==1 and g['A/B/C']['bytes']==2
