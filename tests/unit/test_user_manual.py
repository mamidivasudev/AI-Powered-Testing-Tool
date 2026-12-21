import json
from zipfile import ZipFile

from services.user_manual import Manual, Section, recording_section
from reporting.manual_export import export


def test_manual_requests():
    m = Manual('https://example.org/login')
    assert m.allow('https://example.org/home','GET')
    assert not m.allow('https://example.org:8080/home','GET')
    assert not m.allow('https://other.org/home','GET')
    assert not m.allow('https://example.org/save','POST')
    m.signing_in = True  # page start-up and sign-in
    assert m.allow('https://other.org/recaptcha','POST')  # another host the safety policy already vetted
    assert m.allow('https://example.org/api/login','POST')  # the sign-in request: one write to the site itself
    assert not m.allow('https://example.org/save','POST')
    m.signing_in = False
    assert not m.allow('https://example.org/api/login','POST')
    assert not m.allow('https://example.org/save','DELETE')


def test_workflow_omits_values(tmp_path):
    path = tmp_path/'steps.json'
    path.write_text(json.dumps({'steps':[{'index':1,'action':'fill','value':'example-private',
        'element_fingerprint':{'label':'Name'}},{'index':2,'action':'click','enabled':False}]}))
    s = recording_section(path)
    assert 'Name' in s.text and 'example-private' not in s.text and 'Click' not in s.text


def test_exports(tmp_path):
    result = export(tmp_path,'A & B',[Section('Overview','Open <Test> & review')])
    with ZipFile(result/'User_Manual.docx') as z:
        assert b'&lt;Test&gt;' in z.read('word/document.xml')
    assert (result/'User_Manual.pdf').read_bytes().startswith(b'%PDF')
