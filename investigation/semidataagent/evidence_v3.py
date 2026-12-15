"""Source lineage and bounded process support; no truth inputs."""
from collections import defaultdict
from statistics import median


def process_support(rows):
    """One measurement is one physical observation, regardless of chart/history views."""
    unique = {}
    for row in rows:
        mid = row['measurement_id']
        if mid in unique:
            previous = unique[mid]
            for key in ('wafer_id', 'chamber_id', 'route_step_id', 'recipe_id', 'parameter_id', 'value'):
                if str(previous[key]) != str(row[key]):
                    raise ValueError('Conflicting repeated measurement: ' + mid)
        else:
            unique[mid] = dict(row)
        unique[mid]['alarm'] = bool(unique[mid].get('alarm') or row.get('alarm'))
    groups = defaultdict(list)
    for row in unique.values():
        key = tuple(str(row[k]) for k in ('source', 'chamber_id', 'product_id', 'recipe_id', 'route_step_id', 'parameter_id'))
        groups[key].append(row)
    families = []
    for key, rr in sorted(groups.items()):
        valid = [r for r in rr if r.get('evaluated') and r.get('z') is not None]
        wafers = {r['wafer_id'] for r in valid}
        alarms = {r['wafer_id'] for r in valid if r.get('alarm')}
        mz = median(r['z'] for r in valid) if valid else None
        parameter = min(1., max(0., (abs(mz)-1.)/2.)) if len(wafers)>=5 else 0.
        spc = min(1., max(0., (len(alarms)/len(wafers)-.05)/.45)) if len(wafers)>=5 and len(alarms)>=3 else 0.
        families.append({'series_key':list(key), 'measurement_ids':sorted(r['measurement_id'] for r in rr),
            'parameter_name':rr[0].get('name',rr[0].get('parameter_name')), 'unit':rr[0].get('unit'),
            'limit_versions':sorted({r['limit_version'] for r in valid if r.get('limit_version')}),
            'measurement_time_min':min((str(r['measured_at']) for r in rr if r.get('measured_at')),default=None),
            'measurement_time_max':max((str(r['measured_at']) for r in rr if r.get('measured_at')),default=None),
            'observed':len(rr), 'evaluable':len(valid), 'wafer_count':len(wafers), 'alarm_wafers':len(alarms),
            'median_z':mz, 'parameter_strength':parameter, 'spc_strength':spc,
            'strength':max(parameter,spc), 'alarm_source':'derived_spc', 'independent_equipment_alarm':False})
    return {'strength':max((x['strength'] for x in families),default=0.), 'families':families,
        'observed_measurements':len(unique), 'evaluable_measurements':sum(bool(r.get('evaluated')) for r in unique.values()),
        'alarm_measurements':sum(bool(r.get('alarm')) for r in unique.values()),
        'lineage_policy':'max(parameter, SPC) per series; max across series; history adds zero independent support',
        'independent_equipment_alarm_status':'not_available'}
