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


def test_howto_text_and_hiding_is_off_by_default():
    from services.user_manual import clean, howto, purpose
    assert Manual('https://example.org/login').mask is False
    assert clean('Call 9876543210 or a@b.co') == 'Call 9876543210 or a@b.co'  # test data stays visible
    assert clean('Call 9876543210 or a@b.co', hide=True) == 'Call [hidden] or [hidden]'
    assert purpose('SEARCH') == 'show the matching results' and purpose('Zorp') == ''
    rows = [('Home', 'button', False, False), ('Month', 'dropdown', False, False), ('Phone', 'tel', False, False),
            ('SEARCH', 'button', False, False), ('VIEW', 'button', False, True), ('Include subordinates', 'checkbox', False, False)]
    text = ' '.join(howto(rows, {'home'}))
    assert 'Choose a value in Month' in text and 'Phone' in text and 'Click SEARCH to show the matching results' in text
    assert 'Click VIEW to open more details (on the row you want)' in text and 'Tick Include subordinates' in text
    assert 'Home' not in text  # a menu shown on every page is not repeated


def test_refine_names_the_menus_and_leaves_out_action_buttons():
    m = Manual('https://example.org/login')
    menus = [('Home', 'button', False, False), ('Orders', 'button', False, False), ('SEARCH', 'button', False, False)]
    m.pages = [Section('Sign in', 'Sign in.\nVisible controls'), *[Section(f'Page {i}', 'Open it.\nVisible controls', rows=menus) for i in range(4)]]
    m.refine()
    assert 'Menus on every page: Home, Orders.' in m.pages[1].text and 'Menus on every page' not in m.pages[2].text
    assert 'Click SEARCH to show the matching results.' in m.pages[2].text


def test_recording_becomes_plain_steps_with_expected_result():
    from core.models import Recording
    from services.user_manual import recording_to_section
    rec = Recording.model_validate({
        'id': 1, 'test_case_id': 1, 'base_url': 'https://example.org',
        'steps': [
            {'step_id': 's1', 'index': 1, 'action': 'navigate', 'url_after': 'https://example.org/#/Login'},
            {'step_id': 's2', 'index': 2, 'action': 'fill', 'value': 'secret-value', 'element_fingerprint': {'label': 'Mobile'}},
            {'step_id': 's3', 'index': 3, 'action': 'fill', 'value': 'pw-123', 'sensitive': True, 'element_fingerprint': {'label': 'Password'}},
            {'step_id': 's4', 'index': 4, 'action': 'click', 'element_fingerprint': {'label': 'Login'}},
            {'step_id': 's5', 'index': 5, 'action': 'click', 'is_cleanup': True, 'element_fingerprint': {'label': 'Delete'}},
        ],
        'assertions': [{'assertion_id': 'a1', 'assertion_type': 'text_contains', 'expected_value': 'Welcome'}],
    })
    s = recording_to_section(rec, 'Sign in')
    assert s.title == 'Sign in'
    assert '"Mobile"' in s.text and 'Click "Login"' in s.text
    assert 'secret-value' not in s.text and 'pw-123' not in s.text and 'Password' not in s.text
    assert 'Delete' not in s.text and 'Welcome' in s.text


def test_screenshot_frames_only_the_described_item():
    from io import BytesIO
    from PIL import Image
    from services.user_manual import annotate
    buf = BytesIO(); Image.new('RGB', (200, 100), 'white').save(buf, 'PNG')
    out = Image.open(BytesIO(annotate(buf.getvalue(), [(50, 40, 60, 20)]))).convert('RGB')
    assert out.getpixel((2, 2)) == (255, 255, 255)           # untouched elsewhere
    assert out.getpixel((45, 50)) != (255, 255, 255)         # frame drawn round the item
    assert out.getpixel((80, 50)) != (255, 255, 255)         # light fill inside
    assert annotate(buf.getvalue(), []) is not None           # nothing to frame: plain picture


def test_tidy_and_titles_and_menus_listed_once():
    from services.user_manual import tidy, plain_title
    rows = [('Date Filter', 'dropdown', False, 0, 0, False), ('Date Filter', 'text', False, 0, 0, False),
            ('Date Filter', 'button', False, 0, 0, False), ('Post count : 0', 'button', False, 0, 0, False),
            ('Registered User: 0', 'button', False, 0, 0, False), ('SEARCH', 'button', False, 0, 0, False)]
    assert [r[0] for r in tidy(rows)] == ['Date Filter', 'SEARCH']
    assert plain_title('Total Complaints : 5049') == 'Total Complaints'
    assert plain_title('Emergency Complaints 0') == 'Emergency Complaints'
    assert plain_title('Reports') == 'Reports'
    menus = [(n, 'button', False, 0, 0, False) for n in ('Home', 'Reports', 'Manage Office')]
    m = Manual('https://example.org/login')
    m.pages = [Section(f'Page {i}', 'Menu path: x.\nVisible controls and how to use them\n- Home — Button\n- Reports (required) — Button\n- Name — Enter text',
                       rows=menus + [('Name', 'text', False, 0, 0, False)]) for i in range(4)]
    m.refine()
    t = m.pages[1].text
    assert '- Home' not in t and '- Reports' not in t and '- Name' in t
