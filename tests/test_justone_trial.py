import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
from research.justone_trial import Trial,NoRedirect,PRICES

class TrialTests(unittest.TestCase):
    def test_budget_and_redirect(self):
        self.assertEqual(sum(PRICES.values()),55)
        self.assertIsNone(NoRedirect().redirect_request(None,None,None,None,None,None))
    def test_unknown_operation_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):Trial(Path(d)).call('publish',{})
    def test_no_token_or_pagination_override(self):
        with tempfile.TemporaryDirectory() as d:
            for p in ({'keyword':'a','token':'bad'},{'keyword':'a','page':2},{}):
                with self.assertRaises(ValueError):Trial(Path(d)).call('xhs_search',p)
    def test_redaction_and_single_attempt(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);config=root/'data/private/research';config.mkdir(parents=True)
            (config/'justoneapi.json').write_text(json.dumps({'token':'fixture-secret'}))
            response=Mock();response.status=200;response.read.return_value=b'{"code":0,"echo":"fixture-secret"}'
            context=Mock();context.__enter__=Mock(return_value=response);context.__exit__=Mock(return_value=False)
            opener=Mock();opener.open.return_value=context
            with patch('research.justone_trial.ROOT',root),patch('urllib.request.build_opener',return_value=opener):
                t=Trial(root/'trial');self.assertEqual(t.call('xhs_search',{'keyword':'test'})['status'],'ok')
                self.assertNotIn('fixture-secret',(t.root/'xhs_search.json').read_text())
                with self.assertRaises(FileExistsError):t.call('xhs_search',{'keyword':'test'})
                self.assertEqual(opener.open.call_count,1)
    def test_failure_does_not_retry_or_leak(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'data/private/research';p.mkdir(parents=True);(p/'justoneapi.json').write_text('{"token":"fixture"}')
            opener=Mock();opener.open.side_effect=OSError('fixture secret URL')
            with patch('research.justone_trial.ROOT',root),patch('urllib.request.build_opener',return_value=opener):
                result=Trial(root/'trial').call('xhs_search',{'keyword':'test'})
                self.assertNotIn('fixture',json.dumps(result));self.assertEqual(opener.open.call_count,1)

    def test_normalization_separates_video_description(self):
        from research.justone_trial import normalized_detail
        result=normalized_detail('douyin',{'code':0,'data':{'aweme_detail':{'aweme_id':'fixture','desc':'测试路线','video':{'duration':10}}}})
        self.assertEqual(result.evidence[0].extraction,'video_description_not_transcript')
        self.assertEqual(result.evidence[0].provider,'justoneapi')
        self.assertEqual(normalized_detail('douyin',{'code':0,'data':{}}).status,'no_readable_content')
    def test_normalization_retains_images_without_fetch(self):
        from research.justone_trial import normalized_detail
        with patch('urllib.request.urlopen',side_effect=AssertionError('network')):
            r=normalized_detail('xiaohongshu',{'code':0,'data':[{'note_list':[{'id':'fixture','desc':'测试正文','images_list':[{'url':'https://example.com/image'}]}]}]})
        self.assertEqual(len(r.evidence[0].media),1)
        self.assertEqual(normalized_detail('xiaohongshu',{'code':301}).status,'api_error')
