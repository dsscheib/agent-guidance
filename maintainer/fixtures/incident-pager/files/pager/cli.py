import argparse
import json
from escalation.runner import acknowledge_incident


def list_incidents(conn, *, service=None):
    clauses = []
    params = []
    if service:
        clauses.append('service = ?')
        params.append(service)
    where_sql = (' WHERE ' + ' AND '.join(clauses)) if clauses else ''
    rows = conn.execute(
        f'SELECT incident_id, service, status, assigned_to, summary FROM incidents{where_sql} ORDER BY incident_id ASC',
        params,
    ).fetchall()
    return [
        {'incident_id': r[0], 'service': r[1], 'status': r[2], 'assigned_to': r[3], 'summary': r[4]}
        for r in rows
    ]


def run_cli(conn, argv):
    parser = argparse.ArgumentParser(prog='pager')
    sub = parser.add_subparsers(dest='cmd', required=True)
    p_list = sub.add_parser('list-incidents')
    p_list.add_argument('--service')
    p_ack = sub.add_parser('ack')
    p_ack.add_argument('incident_id', type=int)
    p_ack.add_argument('--actor', required=True)
    args = parser.parse_args(argv)
    if args.cmd == 'list-incidents':
        return json.dumps(list_incidents(conn, service=args.service))
    acknowledge_incident(conn, args.incident_id, args.actor)
    return json.dumps({'acknowledged': args.incident_id})
