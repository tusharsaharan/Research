"""Serial, journaled submissions through the user's dedicated logged-in browser."""
import hashlib
import json
import os
from pathlib import Path
import re
import time
import sys
from urllib.parse import urlencode
from codeforces_browser import evaluate

DATA=Path('backend/data/bench/codeforces700_20261116')
ALTERNATE='--alternate' in sys.argv
ROOT=DATA/('alternate_languages_v1' if ALTERNATE else 'official_codeforces_v1')
HANDLE=os.environ.get('CODEFORCES_RESEARCH_HANDLE','research_test_acc')
DAILY_LIMIT_MESSAGE='You can submit no more than 250 times per day'
FINAL_VERDICTS={
    'OK','FAILED','COMPILATION_ERROR','RUNTIME_ERROR','WRONG_ANSWER',
    'PRESENTATION_ERROR','TIME_LIMIT_EXCEEDED','MEMORY_LIMIT_EXCEEDED',
    'IDLENESS_LIMIT_EXCEEDED','SECURITY_VIOLATED','CRASHED',
    'INPUT_PREPARATION_CRASHED','CHALLENGED','SKIPPED','REJECTED',
}


def atomic(name,obj):
    tmp=ROOT/(name+'.tmp');tmp.write_text(json.dumps(obj,indent=2),encoding='utf-8');tmp.replace(ROOT/name)


def code_from(text):
    candidates=[]
    pattern=r'```(?:kotlin|kt)[^\n]*\n' if ALTERNATE else r'```(?:cpp|c\+\+|cxx)[^\n]*\n'
    for m in re.finditer(pattern,text,re.I):
        end=text.find('```',m.end());code=text[m.end():end if end>=0 else len(text)]
        if re.search(r'\bmain\s*\(',code):candidates.append(code)
    return candidates[-1] if candidates else None


def snapshot():
    return json.loads(evaluate('''JSON.stringify({url:location.href,title:document.title,
      handle:document.querySelector('.lang-chooser a[href*="/profile/"]')?.textContent.trim()||null,
      text:(document.body?.innerText||'').slice(0,6000),
      rows:Array.from(document.querySelectorAll('tr[data-submission-id]')).map(r=>({submission_id:r.getAttribute('data-submission-id'),text:r.innerText}))})'''))


def wait_for_judge(state, existing, deadline):
    path='/api/user.status?'+urlencode({'handle':HANDLE,'from':1,'count':350})
    latest=max((int(r['submission_id']) for r in existing.values()
                if r.get('submission_id') and r['handle']==HANDLE),default=None)
    while time.time()<deadline:
        payload=evaluate('''(async()=>{
          if(location.origin!=='https://codeforces.com')throw Error('Expected Codeforces tab');
          const response=await fetch(PATH,{signal:AbortSignal.timeout(20000)});
          if(!response.ok)throw Error('Codeforces API HTTP '+response.status);
          return response.json();})()'''.replace('PATH',json.dumps(path)))
        if payload['status']!='OK':
            raise RuntimeError('Cannot verify the current Codeforces judging queue')
        rows=payload['result']
        if latest is not None and not any(row['id']==latest for row in rows):
            raise RuntimeError('Latest saved submission is missing from Codeforces history')
        pending=[row['id'] for row in rows if row.get('verdict') not in FINAL_VERDICTS]
        if not pending:
            state.pop('pending_judging',None)
            return
        state.update(status='waiting_for_verdicts',pending_judging=pending,updated=time.time())
        atomic('state.json',state)
        time.sleep(min(60,max(0,deadline-time.time())))
    raise TimeoutError('Submission run deadline reached while waiting for verdicts')


def wait_verified():
    # Observe the normal widget result; never solve, alter, or expose its token.
    return evaluate('''new Promise(resolve=>{
      const ready=()=>{const t=document.querySelector('input[name=turnstileToken],input[name="cf-turnstile-response"]');
        const b=document.querySelector('textarea[name=source]')?.form.querySelector('input[type=submit]');
        return !!b&&!b.disabled&&(!document.querySelector('.cf-turnstile,.turnstile-container')||(!!t&&!!t.value));};
      if(ready()){resolve(true);return;}const timer=setInterval(()=>{if(ready()){clearInterval(timer);clearTimeout(deadline);resolve(true);}},500);
      const deadline=setTimeout(()=>{clearInterval(timer);resolve(false);},300000);
    })''')


def status_receipt(ident,existing):
    result=evaluate('''(async()=>{const response=await fetch('/problemset/status?my=on',{credentials:'same-origin'});
      const doc=new DOMParser().parseFromString(await response.text(),'text/html');
      return {authenticated:Array.from(doc.querySelectorAll('.lang-chooser a')).some(a=>a.getAttribute('href')===PROFILE),
      rows:Array.from(doc.querySelectorAll('tr[data-submission-id]')).map(r=>({submission_id:r.getAttribute('data-submission-id'),text:r.innerText}))};})()'''.replace('PROFILE',json.dumps('/profile/'+HANDLE)))
    if not result['authenticated']:raise RuntimeError('Cannot reconcile authenticated submission status; no retry')
    old={r.get('submission_id') for r in existing.values()}
    return next((r for r in result['rows'] if ident.replace('/','')+' - ' in r['text']
                 and re.search(r'\b'+re.escape(HANDLE)+r'\b',r['text'])
                 and r['submission_id'] not in old),None)


def wait_receipt_navigation(expression):
    try:
        return evaluate(expression)
    except RuntimeError as exc:
        if 'Inspected target navigated or closed' not in str(exc) and 'Execution context was destroyed' not in str(exc):
            raise
        # The status-page navigation may destroy the observer's old context.
        # Reconnect read-only; never click Submit again because of this event.
        time.sleep(5)
        return None


def main():
    ROOT.mkdir(exist_ok=True)
    jobs=[]
    for split in ('train','test'):
        problems={r['id']:r for r in map(json.loads,(DATA/f'{split}_problems.jsonl').open(encoding='utf-8'))}
        source=ROOT/'responses.jsonl' if ALTERNATE else DATA/'qwen_answers_v1'/f'{split}_responses.jsonl'
        for line in source.open(encoding='utf-8'):
            row=json.loads(line)
            if ALTERNATE and row['split']!=split:continue
            jobs.append((split,problems[row['id']],row))
    started=time.time()
    run_deadline=min(started+86400,float(os.environ.get('CODEFORCES_RESEARCH_DEADLINE',started+86400)))
    if snapshot()['handle']!=HANDLE:raise RuntimeError('Dedicated browser is signed in as a different account')
    state={'status':'preparing','started':started,'deadline':run_deadline,'processed':0,'handle':HANDLE}
    atomic('state.json',state)
    journal=ROOT/'submission_journal.jsonl'
    existing={}
    if journal.exists():
        for line in journal.open(encoding='utf-8'):
            r=json.loads(line);existing[r['id']]=r
    if (ROOT/'attempt_in_flight.json').exists():
        attempt=json.loads((ROOT/'attempt_in_flight.json').read_text())
        if attempt['id'] not in existing and not attempt.get('reconciled'):raise RuntimeError('Unresolved prior submission; reconcile manually before resuming')
    last_submit=time.time()
    try:
        with journal.open('a',encoding='utf-8') as sink:
            for split,problem,row in jobs:
                ident=row['id']
                compiler_id=row.get('program_type_id','54')
                if ident in existing:
                    state['processed']+=1;continue
                if time.time()>=run_deadline:raise TimeoutError('Submission run deadline reached')
                code=code_from(row['raw']['message']['content'])
                record={'id':ident,'split':split,'handle':HANDLE,'label':None}
                if compiler_id == '54' and ident.startswith('1212/'):
                    record.update(status='not_submitted',
                                  reason='Frozen GNU G++17 compiler unavailable per official contest language notice',
                                  observed_url='https://codeforces.com/contest/1212/problem/A',
                                  advertised_languages=['Kotlin 1.7.20', 'Kotlin 1.9.21', 'Kotlin 2.2.0'])
                elif not code:
                    record.update(status='not_submitted',reason='no extractable C++ main; not an official verdict')
                elif not problem.get('input_format'):
                    record.update(status='not_submitted',reason='nonstandard interface needs review')
                else:
                    # This explicit cooldown caps submission traffic, never retries errors.
                    time.sleep(max(0,60-(time.time()-last_submit)))
                    wait_for_judge(state,existing,run_deadline)
                    current=snapshot()
                    if '/problemset/submit/'+ident not in current['url']:
                        evaluate('location.href='+json.dumps('https://codeforces.com/problemset/submit/'+ident)+'; "navigating"')
                        time.sleep(6)
                    page=snapshot()
                    if DAILY_LIMIT_MESSAGE in page['text']:
                        raise RuntimeError('Codeforces daily submission limit reached before click')
                    # A navigation can still be loading, or the old document can
                    # briefly remain visible. Observe only; do not navigate/click again.
                    deadline=time.time()+45
                    while '/problemset/submit/'+ident not in page['url'] and page['url']!='https://codeforces.com/problemset/status?my=on' and time.time()<deadline:
                        time.sleep(2)
                        page=snapshot()
                    if page['handle']!=HANDLE:raise RuntimeError('Login/account changed or challenge encountered')
                    if '/problemset/submit/'+ident not in page['url']:
                        if page['url']=='https://codeforces.com/problemset/status?my=on':
                            record.update(status='not_submitted',reason='submission route redirected to status; official judging unavailable, not a WRONG verdict',observed_url=page['url'])
                            sink.write(json.dumps(record,ensure_ascii=False)+'\n');sink.flush()
                            existing[ident]=record
                            state.update(status='running',processed=state['processed']+1,last_id=ident,updated=time.time())
                            atomic('state.json',state)
                            print(json.dumps({'processed':state['processed'],'id':ident,'status':record['status'],'reason':record['reason']}),flush=True)
                            continue
                        raise RuntimeError('Unexpected submission URL')
                    languages=evaluate("Array.from(document.querySelector('select[name=programTypeId]').options).map(o=>({id:o.value,name:o.text}))")
                    if not any(lang['id']==compiler_id for lang in languages):
                        record.update(status='not_submitted',reason='Frozen GNU G++17 compiler unavailable for this problem; source not translated or retried',available_languages=languages)
                        sink.write(json.dumps(record,ensure_ascii=False)+'\n');sink.flush()
                        existing[ident]=record
                        state.update(status='running',processed=state['processed']+1,last_id=ident,updated=time.time())
                        atomic('state.json',state)
                        print(json.dumps({'processed':state['processed'],'id':ident,'status':record['status'],'reason':record['reason']}),flush=True)
                        continue
                    fill='''(()=>{const source=document.querySelector('textarea[name=source]');
                      if(!source)throw Error('No source field');source.value=CODE;
                      const cm=document.querySelector('.CodeMirror');if(cm&&cm.CodeMirror)cm.CodeMirror.setValue(CODE);
                      const lang=document.querySelector('select[name=programTypeId]');
                      if(!Array.from(lang.options).some(o=>o.value===COMPILER))throw Error('Selected compiler unavailable');
                      lang.value=COMPILER;lang.dispatchEvent(new Event('change',{bubbles:true}));
                      return {length:source.value.length,language:lang.value};})()'''.replace('COMPILER',json.dumps(compiler_id)).replace('CODE',json.dumps(code))
                    prepared=evaluate(fill)
                    assert prepared['length']==len(code) and prepared['language']==compiler_id
                    if not wait_verified():raise RuntimeError('ANTI_BOT_VERIFICATION_REQUIRED: verification did not finish within 5min; no click issued')
                    if time.time()>=run_deadline:raise TimeoutError('Submission run deadline reached before click')
                    record['code_sha256']=hashlib.sha256(code.encode()).hexdigest()
                    record['language']=row.get('language','GNU G++17 7.3.0')
                    atomic('attempt_in_flight.json',record)
                    evaluate('document.querySelector("textarea[name=source]").form.querySelector("input[type=submit]").click(); "clicked"')
                    last_submit=time.time();time.sleep(8)
                    wait_receipt_navigation('''new Promise(resolve=>{
                      const ready=()=>!!document.querySelector('tr[data-submission-id]');
                      if(ready()){resolve(true);return;}
                      const observer=new MutationObserver(()=>{if(ready()){observer.disconnect();resolve(true);}});
                      observer.observe(document.documentElement,{childList:true,subtree:true});
                      setTimeout(()=>{observer.disconnect();resolve(false);},20000);
                    })''')
                    page=snapshot()
                    if not page['rows'] and 'Please complete the anti-bot verification' in page['text']:
                        receipt=status_receipt(ident,existing)
                        if receipt:
                            page['rows']=[receipt]
                    if (not page['rows'] and page['handle']==HANDLE
                            and page['url'].split('?',1)[0]=='https://codeforces.com/problemset/status'):
                        receipt=status_receipt(ident,existing)
                        if receipt:
                            page['rows']=[receipt]
                    if not page['rows']:
                        if DAILY_LIMIT_MESSAGE in page['text']:
                            raise RuntimeError('Codeforces daily submission limit reached; keep this item pending')
                        if 'Please complete the anti-bot verification' in page['text'] or 'Just a moment' in page['title']:
                            raise RuntimeError('ANTI_BOT_VERIFICATION_REQUIRED: complete the normal browser verification and manually click Submit once; reconcile receipt before resume. No automatic resubmission.')
                        raise RuntimeError('No submission receipt; inspect browser, no automatic retry')
                    receipt=page['rows'][0]
                    target=ident.replace('/','')
                    if target+' - ' not in receipt['text'] or HANDLE not in receipt['text']:
                        raise RuntimeError('Receipt does not match target; reconcile manually')
                    if receipt['submission_id'] in {v.get('submission_id') for v in existing.values()}:
                        raise RuntimeError('Duplicate receipt; no new submission confirmed')
                    record.update(status='submitted',**receipt)
                    txt=receipt['text']
                    if 'Accepted' in txt:record['label']='CORRECT'
                    elif re.search(r'Wrong answer|Runtime error|Compilation error|Time limit exceeded|Memory limit exceeded|Idleness limit exceeded|Output limit exceeded',txt,re.I):record['label']='WRONG'
                    record['submission_url']='https://codeforces.com/contest/'+ident.split('/')[0]+'/submission/'+receipt['submission_id']
                sink.write(json.dumps(record,ensure_ascii=False)+'\n');sink.flush()
                existing[ident]=record
                state.update(status='running',processed=state['processed']+1,last_id=ident,updated=time.time())
                atomic('state.json',state)
                print(json.dumps({'processed':state['processed'],'id':ident,
                                  'submission_id':record.get('submission_id'),
                                  'label':record.get('label'),'status':record['status']}),flush=True)
        wait_for_judge(state,existing,run_deadline)
        state.update(status='submissions_complete',updated=time.time());atomic('state.json',state)
    except Exception as exc:
        state.update(status='stopped',error=repr(exc),updated=time.time());atomic('state.json',state);raise


if __name__=='__main__':main()
