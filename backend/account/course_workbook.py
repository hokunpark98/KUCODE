"""Read raw form-export workbooks without depending on row or column order."""
import re
import unicodedata
import pandas as pd

HEADERS = {
    'id': {'학번', 'id', 'studentid', 'studentnumber'},
    'name': {'이름', '성명', 'name', 'studentname'},
    'github_id': {'깃허브id', '깃허브아이디', 'githubid', 'github', 'githubusername', '깃허브계정'},
    'department': {'학과', '학부', '학과or학부', 'department'},
    'double_major': {'이중전공', '복수전공', 'doublemajor'},
    'college': {'단과대학', '대학', 'college'},
    'primary_email': {'이메일', '이메일주소', 'email', 'primaryemail'},
    'secondary_email': {'보조이메일', '보조이메일주소', 'secondaryemail'},
}
REQUIRED = {'id', 'name', 'github_id'}

def text_cell(value):
    if pd.isnull(value):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip() or None

def header_key(value):
    value = unicodedata.normalize('NFKC', text_cell(value) or '').lower().strip()
    value = re.split(r'[\n(]', value, maxsplit=1)[0]
    value = re.sub(r'[^a-z0-9가-힣]', '', value)
    return next((key for key, aliases in HEADERS.items() if value in aliases), None)

def workbook_rows(frame, start=0, raw=True):
    for index, row in frame.iloc[start:start+25].iterrows():
        columns = {}
        duplicates = set()
        for col, value in enumerate(row):
            key = header_key(value)
            if key and key in columns:
                duplicates.add(key)
            elif key:
                columns[key] = col
        if REQUIRED <= columns.keys():
            if REQUIRED & duplicates:
                raise ValueError('학번, 이름 또는 GitHub ID 열이 중복됩니다.')
            for key in duplicates:
                columns.pop(key, None)
            return student_rows(frame.iloc[index+1:], columns)
    if raw:
        raise ValueError('첫 25행 안에서 학번, 이름, GitHub ID 헤더를 찾지 못했습니다.')
    return student_rows(frame.iloc[start:], {key:i for i,key in enumerate(HEADERS)})

def student_rows(frame, columns):
    students, missing = {}, []
    for index, row in frame.iterrows():
        item = {key: text_cell(row.iloc[col]) if col < len(row) else None for key,col in columns.items()}
        if not any(item.values()):
            continue
        if all(header_key(item.get(key)) == key for key in REQUIRED):
            continue
        if not all(item.get(key) for key in REQUIRED):
            missing.append(int(index)+1)
            continue
        if not item['id'].isdigit() or len(item['id']) > 50 or len(item['name']) > 100:
            raise ValueError(f'{index+1}행의 학번 또는 이름 형식을 확인해 주세요.')
        if not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?', item['github_id']):
            missing.append(int(index)+1)
            continue
        old = students.get(item['id'])
        if old and (old['github_id'].casefold() != item['github_id'].casefold() or old['name'] != item['name']):
            raise ValueError(f'{index+1}행에 같은 학번의 서로 다른 정보가 있습니다.')
        students.setdefault(item['id'], item)
    if not students:
        raise ValueError('등록할 유효한 수강생 행이 없습니다.')
    return list(students.values()), missing
