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
    assert m.allow('https://example.org/api/login','POST')  # signing in again after a page restart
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
    assert 'The menus Home and Orders are on every page.' in m.pages[1].text and 'on every page' not in m.pages[2].text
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


def test_read_style_posts_allowed_but_changes_blocked():
    m = Manual('https://example.org/login')
    m.signing_in = False
    base = 'https://example.org/api/services/'
    for ok in ('user/UserModuleMenusByUserIdNew', 'dashboard/KPIFilter/PIS', 'Area/GetListSysUserFavoriteByName',
               'Admin/GetAllPrintLayoutByUser', 'report/SearchPatients'):
        assert m.allow(base + ok, 'POST'), ok
    for bad in ('patient/SavePatient', 'patient/GetOrCreate', 'order/DeleteOrder', 'signalr/send',
                'user/UpdateUser', 'Login/ResetPassword', 'billing/ApproveBill', 'patient/Patient'):
        assert not m.allow(base + bad, 'POST'), bad
    assert not m.allow('https://other.org/api/GetList', 'POST')  # other sites: never
    assert not m.allow(base + 'Get', 'DELETE') and not m.allow(base + 'GetList', 'PUT')


def test_sign_in_request_always_allowed_on_the_site_only():
    m = Manual('https://example.org/login')
    m.signing_in = False
    assert m.allow('https://example.org/api/services/Login/LoginUser', 'POST')
    assert m.allow('https://example.org/api/services/Login/LoginUser', 'POST')
    assert not m.allow('https://other.org/api/Login/LoginUser', 'POST')


def test_skipped_menus_are_listed_at_the_end():
    m = Manual('https://example.org/login')
    m.skipped(['Manage', 'Data Definitions'], 'Locator.click: Timeout 15000ms exceeded.')
    m.skipped(['Manage', 'Data Definitions'], 'again')
    m.skipped(['Strategy'], 'Locator.wait_for: Timeout 3500ms exceeded.')
    assert [n for n, _ in m.skipped_items] == ['Manage > Data Definitions', 'Strategy']
    assert 'covered' in m.skipped_items[0][1] and 'not be found' in m.skipped_items[1][1]


def test_repeated_parts_are_left_out_and_names_are_clear():
    from services.user_manual import tidy, purpose
    rows = [('Search', 'text', False, 0, 0, False), ('Search', 'button', False, 0, 0, False)]
    assert [r[0] for r in tidy(rows)] == ['Search box', 'Search button']
    assert purpose('TRANSFER CHARGE') and purpose('ASSIGN POST')

    menus = [(n, 'button', False, False) for n in ('Home', 'Orders', 'Reports')]
    own = lambda *x: [(n, k, False, False) for n, k in x]  # noqa: E731
    pages = [
        Section('Sign in', 'Sign in.\nVisible controls\n- Phone — Enter text', rows=own(('Phone', 'text'))),
        Section('Home', 'Start.\nVisible controls and how to use them\n- Home — Button\n- Orders — Button\n- Reports — Button', rows=menus),
        Section('Orders', 'Menu path: Orders.\nVisible controls and how to use them\n- Name — Enter text\n- SEARCH — Click to show the matching results',
                rows=menus + own(('Name', 'text'), ('SEARCH', 'button'))),
        Section('Orders > Pop A', 'This opens as a pop-up window on the Orders screen.\nVisible controls and how to use them\n- Close — Click\n- Name — Enter text\n- Assign — Button\n',
                rows=menus + own(('Close', 'button'), ('Name', 'text'), ('Assign', 'button'))),
        Section('Orders > Pop B', 'This opens as a pop-up window on the Orders screen.\nVisible controls and how to use them\n- Close — Click\n- Assign — Button\n',
                rows=menus + own(('Close', 'button'), ('Assign', 'button'))),
    ]
    m = Manual('https://example.org/login')
    m.pages = pages
    m.refine()
    titles = [p.title for p in m.pages]
    assert 'Home' in titles and 'Sign in' in titles               # the menus-only page stays, with its picture
    assert 'landing page' in m.pages[1].text and 'Home, Orders and Reports' in m.pages[1].text
    assert 'are on every page' not in m.pages[2].text                 # said once, on the first real section
    assert '- Name' in m.pages[2].text and '- Name' not in m.pages[3].text and '- Assign' not in m.pages[3].text and '- Assign' not in m.pages[4].text
    assert '- Close' in m.pages[3].text                             # a pop-up keeps its own Close


def test_sign_in_page_is_optional():
    m = Manual('https://example.org/login', signin=False)
    assert m.signin is False and Manual('https://example.org/login').signin is True


def test_screen_is_described_in_sentences_and_exports(tmp_path):
    from services.user_manual import describe
    rows = [('Rows per page:', 'dropdown', False, False), ('Search', 'text', False, False),
            ('EXPORT SELECTED DATA TO EXCEL', 'button', False, False), ('Next Page', 'button', False, False),
            ('Previous Page', 'button', False, False), ('VIEW', 'button', False, True)]
    purpose_text, tasks = describe('My Complaints', rows, set())
    assert purpose_text.startswith('My Complaints shows a list of records')
    assert 'To find a record, type in Search.' in tasks
    assert 'Use Next Page and Previous Page to move between pages, and change Rows per page' in tasks
    assert 'To open an item, click VIEW on its row.' in tasks and 'click EXPORT SELECTED DATA TO EXCEL' in tasks
    assert 'Click Next Page to' not in tasks  # one sentence for the group, not one line per button
    page = Section('My Complaints', '', head='Menu path: My Complaints.', purpose=purpose_text, tasks=tasks,
                   controls=['- Search — Enter text'])
    from services.user_manual import compose
    page.text = compose(page)
    result = export(tmp_path, 'Doc', [page])
    with ZipFile(result/'User_Manual.docx') as z:
        xml = z.read('word/document.xml')
    assert b'What you can do' in xml and b'ListBullet' in xml


def test_description_says_each_button_once_and_names_boxes_properly():
    from services.user_manual import describe
    rows = [('Search box', 'text', False, False), ('Search button', 'button', False, False),
            ('VIEW', 'button', False, False), ('VIEW', 'button', False, False), ('VIEW', 'button', False, False),
            ('Rows per page:', 'dropdown', False, False)]
    _, tasks = describe('Orders', rows, set())
    assert tasks.count('click VIEW') + tasks.count('Click VIEW') == 1
    assert 'type in the Search box' in tasks and 'click the Search button' in tasks
    assert 'Rows per page:' not in tasks


def test_blocked_outside_addresses_are_reported_for_the_question():
    import re
    summary = ('Auto-login did not leave the login page. Not loaded because the host is not in Allowed Asset Hosts: '
               'fonts.cdnfonts.com, speed.cloudflare.com.')
    m = re.search(r'Allowed Asset Hosts: (.+?)\.(?:\s|$)', summary)
    assert [h.strip() for h in m.group(1).split(',')] == ['fonts.cdnfonts.com', 'speed.cloudflare.com']
    assert Manual('https://example.org/login').blocked_assets == []


def test_manual_is_named_after_the_application():
    from services.user_manual import app_title
    assert app_title('HIMS_ERP_1.0') == 'HIMS ERP 1.0'
    assert app_title('Rajasthan Road Asset Management System') == 'Rajasthan Road Asset Management System'
    assert app_title('Login') == '' and app_title('React App') == '' and app_title('') == ''
    m = Manual('https://gujmarg.satragroup.in/#/Login')
    assert m.app_name == 'Gujmarg'                      # no useful title: the address says it
    m.title_login = 'HIMS ERP'
    assert m.app_name == 'HIMS ERP'
    m.title_app = 'Road Asset System'
    assert m.app_name == 'Road Asset System'            # the title after sign-in wins
