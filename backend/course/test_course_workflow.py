from io import BytesIO
import unittest
import pandas as pd
from openpyxl import Workbook
from account.course_workbook import workbook_rows
from course.matching import filename_identity, plan_course_matching

class CourseWorkflowTests(unittest.TestCase):
    def rows(self, values, start=0, raw=True):
        buf = BytesIO()
        wb = Workbook()
        for row in values:
            wb.active.append(row)
        wb.save(buf)
        buf.seek(0)
        return workbook_rows(pd.read_excel(buf, header=None, dtype=object), start=start, raw=raw)

    def test_original_xlsx_forms_and_empty_or_title_row(self):
        fields = ['학번','이름','깃허브 ID ( *대소문자 구분)','학과 or 학부']
        student = ['2026001234','가상 학생','test-2026','컴퓨터학과']
        for rows in ([fields,student], [['제목'],['타임스탬프','이메일 주소']+fields,
                     ['2026-11-25','example@example.invalid']+student],
                     [list(reversed(fields)),list(reversed(student))]):
            with self.subTest(rows=rows):
                found, missing = self.rows(rows)
                self.assertEqual(found[0]['id'],student[0])
                self.assertEqual(found[0]['github_id'],student[2])
                self.assertFalse(missing)

    def test_legacy_and_bad_header_and_duplicates(self):
        students, _ = self.rows([['DATA302-00',2026,2,'비전','가상교수',None],
                                 [2026001234,'가상학생','test-2026']],start=1,raw=False)
        self.assertEqual(len(students),1)
        with self.assertRaises(ValueError):
            self.rows([['학번','이름'],[2026001234,'가상학생']])
        with self.assertRaises(ValueError):
            self.rows([['학번','이름','GitHub ID'],[1,'가','one'],[1,'가','other']])

    def test_filename_identity(self):
        self.assertEqual(filename_identity('v262RCSAI20201-기초.xlsx'),(2026,2,'CSAI202-01'))
        self.assertEqual(filename_identity('20262RCOSE34102-운영.xlsx'),(2026,2,'COSE341-02'))
        self.assertIsNone(filename_identity('기초.xlsx'))

    def test_normalized_matching_and_safe_existing_links(self):
        courses = [(1,2026,2,'DATA302-00','vision','262RDATA30200'),
                   (2,2026,2,'COSE341-01','OS1','20262COSE341-01'),
                   (3,2026,2,'COSE341-02','OS2','20262COSE341-02'),
                   (4,2026,1,'DATA302-00','old','261RDATA30200')]
        repos = [(11,'20262RDATA30200'),(12,'20262R-팀-DATA30200'),(13,'262RCOSE34102'),
                 (14,'262RTEAMCOSE34101'),(15,'261R-DATA30200'),(16,'262R-COSE99999'),
                 (17,'262RgroupDATA30200'),(18,'2620R-DATA30200'),(19,'262RDATA30200-x-COSE34102')]
        rows, additions, missing = plan_course_matching(courses, repos, [(17,4)],(2026,2))
        self.assertEqual({(c,r) for c,r,_ in additions},{(1,11),(1,12),(3,13),(2,14)})
        self.assertEqual(missing,1)
        self.assertEqual(rows[0]['legacy'],1)
        self.assertEqual(rows[0]['new'],1)
        self.assertEqual(rows[0]['conflicts'],2)
