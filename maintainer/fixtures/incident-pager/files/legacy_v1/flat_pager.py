def find_v1_oncall(schedule_rows, ts_str):
    for row in schedule_rows:
        if row['start'] <= ts_str <= row['end']:
            return row['user']
    return 'fallback'
