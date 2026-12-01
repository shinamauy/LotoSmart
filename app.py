import os, sqlite3, secrets, random, hmac, time, math, io, json, urllib.request
from collections import Counter
from datetime import datetime, timezone
from flask import send_file, jsonify
from pathlib import Path
try:
    from psycopg import IntegrityError
except ImportError:
    IntegrityError=sqlite3.IntegrityError
from flask import Flask, request, session, redirect, url_for, render_template_string, abort
from werkzeug.security import generate_password_hash, check_password_hash
app=Flask(__name__)
base=Path(__file__).resolve().parent
key=base/'.secret'
if not os.environ.get('SECRET_KEY') and not key.exists(): key.write_text(secrets.token_hex(32))
app.secret_key=os.environ.get('SECRET_KEY') or key.read_text()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=os.getenv('HTTPS_ONLY')=='1')
MODES={'Mega-Sena':(1,60,6,20),'Lotofácil':(1,25,15,20),'Quina':(1,80,5,15),'Lotomania':(0,99,50,50),'Dupla Sena':(1,50,6,15)}
def db():
    if os.getenv('DATABASE_URL'):
        import psycopg
        from psycopg.rows import dict_row
        class Adapter:
            def __init__(self): self.c=psycopg.connect(os.environ['DATABASE_URL'],row_factory=dict_row)
            def execute(self,q,args=()): return self.c.execute(q.replace('?', '%s'),args)
            def executemany(self,q,args): return self.c.cursor().executemany(q.replace('?', '%s'),args)
            def __enter__(self): return self
            def __exit__(self,*a): return self.c.__exit__(*a)
        return Adapter()
    c=sqlite3.connect(os.getenv('DATABASE_PATH',str(base/'dados.db'))); c.row_factory=sqlite3.Row; return c
with db() as c:
    pk='BIGSERIAL PRIMARY KEY' if os.getenv('DATABASE_URL') else 'INTEGER PRIMARY KEY'
    c.execute(f'CREATE TABLE IF NOT EXISTS users(id {pk}, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL, created BIGINT NOT NULL, paid_until BIGINT DEFAULT 0, blocked INTEGER DEFAULT 0)')
    c.execute(f'CREATE TABLE IF NOT EXISTS games(id {pk}, user_id BIGINT NOT NULL, mode TEXT NOT NULL, numbers TEXT NOT NULL, created TEXT DEFAULT \'\')')
    c.execute('CREATE TABLE IF NOT EXISTS payments(id TEXT PRIMARY KEY, user_id BIGINT NOT NULL, plan TEXT NOT NULL, amount INTEGER NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, user_id BIGINT NOT NULL, plan TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS resets(token TEXT PRIMARY KEY, user_id BIGINT NOT NULL, expires BIGINT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS draws(mode TEXT NOT NULL, contest INTEGER NOT NULL, numbers TEXT NOT NULL, PRIMARY KEY(mode,contest))')
    c.execute('CREATE TABLE IF NOT EXISTS attempts(email TEXT PRIMARY KEY, count INTEGER NOT NULL, until_time BIGINT NOT NULL)')
PLANS={'mensal':(1990,30),'anual':(19990,365)}
def user():
    with db() as c: return c.execute('SELECT * FROM users WHERE id=?',(session.get('uid',0),)).fetchone()
def admin(u): return bool(u and u['email']==os.getenv('ADMIN_EMAIL','').lower())
def active(u): return bool(u and not u['blocked'] and (admin(u) or max(u['created']+259200,u['paid_until'])>time.time()))
def mp(path,body=None):
    token=os.environ['MP_ACCESS_TOKEN']; req=urllib.request.Request('https://api.mercadopago.com'+path,data=json.dumps(body).encode() if body is not None else None,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=15) as r: return json.load(r)
@app.before_request
def csrf():
    if 'csrf' not in session: session['csrf']=secrets.token_hex(32)
    if request.method=='POST' and request.endpoint!='webhook' and not hmac.compare_digest(session['csrf'],request.form.get('csrf','')): abort(400)
HTML='''<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>LotoSmart 2.0</title><style>
*{box-sizing:border-box}body{margin:0;background:#f0f5f3;color:#18352e;font:16px system-ui}header{background:#123e32;color:white;padding:22px max(5%,calc((100% - 960px)/2));display:flex;justify-content:space-between;align-items:center;gap:15px}main{max-width:960px;margin:32px auto;padding:0 18px}.panel{background:white;border:1px solid #dce7e1;border-radius:18px;padding:26px;margin-bottom:20px;box-shadow:0 6px 24px #123e3209}.auth{max-width:440px;margin:60px auto}h1{font-size:28px;margin-top:0}h2{font-size:20px}label{display:block;font-weight:600;margin:14px 0 6px}input,select,button{font:inherit;padding:12px;border-radius:9px;border:1px solid #b9cdc4;width:100%}button{background:#147c55;color:white;border:0;cursor:pointer;font-weight:650;margin-top:16px}button:hover{background:#105f42}a{color:#147c55}header button{margin:0;background:#ffffff22}small,.muted{color:#62786f}.fields{display:grid;grid-template-columns:2fr 1fr 1fr;gap:15px}.balls{display:flex;flex-wrap:wrap;gap:7px;margin:10px 0 20px}.ball{background:#147c55;color:white;border-radius:50%;width:38px;height:38px;display:grid;place-items:center;font-weight:650}.error{color:#a52a2a}.history{border-top:1px solid #dce7e1;padding:12px 0;overflow-wrap:anywhere}@media(max-width:600px){.fields{grid-template-columns:1fr}.panel{padding:18px}} </style><header><strong>LOTOSMART 2.0</strong>{% if session.get('uid') %}<form method="post" action="{{url_for('logout')}}"><input type="hidden" name="csrf" value="{{session.csrf}}"><button>Sair</button></form>{% endif %}</header><main>{% if session.get('uid') %}<p><a href="/">Gerador</a> · <a href="/assinatura">Assinatura</a> · <a href="/estatisticas">Resultados e estatísticas</a> · <a href="/admin">Administração</a></p>{% endif %}
{% if page in ['login','cadastro'] %}<section class="panel auth"><h1>{{'Entrar' if page=='login' else 'Criar conta'}}</h1><p class="muted">Acesse seu gerador e histórico pessoal.</p>{% if error %}<p class="error">{{error}}</p>{% endif %}<form method="post"><input type="hidden" name="csrf" value="{{session.csrf}}"><label>E-mail</label><input name="email" type="email" required maxlength="254" autocomplete="email"><label>Senha</label><input name="password" type="password" required maxlength="128" autocomplete="{{'current-password' if page=='login' else 'new-password'}}"><button>{{'Entrar' if page=='login' else 'Cadastrar'}}</button></form><p><a href="/recuperar">Esqueci minha senha</a></p><p><a href="{{url_for('auth',page='cadastro' if page=='login' else 'login')}}">{{'Criar uma conta' if page=='login' else 'Voltar ao login'}}</a></p></section>
{% else %}<section class="panel"><h1>Gerador de números</h1><p class="muted">Escolha a modalidade e gere combinações aleatórias.</p>{% if error %}<p class="error">{{error}}</p>{% endif %}<form method="post"><input type="hidden" name="csrf" value="{{session.csrf}}"><div class="fields"><div><label>Modalidade</label><select name="mode" id="mode">{% for name in modes %}<option {% if name==mode %}selected{% endif %}>{{name}}</option>{% endfor %}</select></div><div><label>Dezenas</label><select name="count" id="count"></select></div><div><label>Jogos</label><input type="number" name="qty" min="1" max="50" value="{{qty}}" required></div></div><label>Dezenas fixas (separadas por espaço)</label><input name="fixed"><label>Dezenas excluídas</label><input name="excluded"><button>Gerar números aleatórios</button></form></section>{% if games %}<section class="panel"><h2>Jogos gerados · {{mode}}</h2><div id="results">{% for game in games %}<small>Jogo {{loop.index}}</small><div class="balls">{% for n in game.split() %}<span class="ball">{{n}}</span>{% endfor %}</div>{% endfor %}</div><button id="copy">Copiar jogos</button></section>{% endif %}<section class="panel"><h2>Histórico recente</h2><a href="/exportar/xlsx">Excel</a> · <a href="/exportar/pdf">PDF</a>{% for g in history %}<div class="history"><strong>{{g.mode}}</strong> <small>{{g.created}} UTC</small><div>{{g.numbers}}</div></div>{% else %}<p class="muted">Nenhum jogo gerado.</p>{% endfor %}</section><p class="muted">Combinações aleatórias não preveem sorteios. Aposte com responsabilidade, somente se maior de 18 anos.</p><script>const modes={{modes|tojson}},m=document.querySelector('#mode'),c=document.querySelector('#count');function update(v){c.replaceChildren();for(let i=modes[m.value][2];i<=modes[m.value][3];i++)c.add(new Option(i,i));if(v)c.value=v}update({{count|tojson}});m.onchange=()=>update();const b=document.querySelector('#copy');if(b)b.onclick=async()=>{try{await navigator.clipboard.writeText([...document.querySelectorAll('.balls')].map(x=>[...x.children].map(y=>y.textContent).join(' ')).join('\\n'));b.textContent='Copiado!'}catch(e){b.textContent='Selecione os números para copiar'}}</script>{% endif %}</main></html>'''
@app.route('/<any(login,cadastro):page>',methods=['GET','POST'])
def auth(page):
    error=''
    if request.method=='POST':
        email=request.form.get('email','').strip().lower(); pw=request.form.get('password','')
        with db() as c:
            if page=='cadastro':
                if '@' not in email or len(email)>254 or not 8<=len(pw)<=128: error='Informe um e-mail válido e senha de 8 a 128 caracteres.'
                else:
                    try:
                        c.execute('INSERT INTO users(email,password,created) VALUES (?,?,?)',(email,generate_password_hash(pw),int(time.time()))); return redirect(url_for('auth',page='login'))
                    except (sqlite3.IntegrityError, IntegrityError): error='E-mail já cadastrado.'
            else:
                a=c.execute('SELECT * FROM attempts WHERE email=?',(email,)).fetchone()
                if a and a['until_time']>time.time() and a['count']>=5: return 'Tente novamente em 15 minutos',429
                u=c.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
                if u and len(pw)<=128 and check_password_hash(u['password'],pw):
                    c.execute('DELETE FROM attempts WHERE email=?',(email,)); session.clear(); session['uid']=u['id']; return redirect(url_for('index'))
                c.execute('INSERT INTO attempts(email,count,until_time) VALUES (?,?,?) ON CONFLICT(email) DO UPDATE SET count=excluded.count,until_time=excluded.until_time',(email,(a['count']+1 if a and a['until_time']>time.time() else 1),int(time.time())+900)); error='E-mail ou senha inválidos.'
    return render_template_string(HTML,page=page,error=error)
@app.post('/logout')
def logout():
    session.clear(); return redirect(url_for('auth',page='login'))
@app.route('/',methods=['GET','POST'])
def index():
    if not session.get('uid'): return redirect(url_for('auth',page='login'))
    if not active(user()): return redirect('/assinatura')
    mode='Mega-Sena'; count=6; qty=5; games=[]; error=''
    with db() as c:
        if request.method=='POST':
            try:
                mode=request.form['mode']; lo,hi,mn,mx=MODES[mode]; count=int(request.form['count']); qty=int(request.form['qty'])
                if not mn<=count<=mx or not 1<=qty<=50: raise ValueError()
                fixed=set(map(int,request.form.get('fixed','').split())); excluded=set(map(int,request.form.get('excluded','').split())); universe=set(range(lo,hi+1)); pool=sorted(universe-fixed-excluded); k=count-len(fixed)
                if not fixed|excluded <= universe or fixed&excluded or not 0<=k<=len(pool) or math.comb(len(pool),k)<qty: raise ValueError()
                seen=set(); rng=random.SystemRandom()
                while len(games)<qty:
                    g=' '.join(f'{n:02d}' for n in sorted(fixed.union(rng.sample(pool,k))))
                    if g not in seen: seen.add(g); games.append(g)
                c.executemany('INSERT INTO games(user_id,mode,numbers,created) VALUES (?,?,?,?)',[(session['uid'],mode,g,datetime.now(timezone.utc).isoformat()) for g in games])
            except (ValueError,KeyError): error='Configuração inválida.'; mode='Mega-Sena'; count=6; qty=5
        history=c.execute('SELECT * FROM games WHERE user_id=? ORDER BY id DESC LIMIT 100',(session['uid'],)).fetchall()
    return render_template_string(HTML,page='index',modes=MODES,mode=mode,count=count,qty=qty,games=games,history=history,error=error)
PAGE='''<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>LotoSmart</title><style>body{font:16px system-ui;background:#eef5f1;color:#123e32;max-width:900px;margin:40px auto;padding:20px}section{background:white;padding:24px;border-radius:16px}input,button,select{padding:10px;margin:6px;max-width:90%}button{background:#147c55;color:white;border:0;border-radius:8px}a{color:#147c55}td,th{padding:8px;text-align:left}table{width:100%}</style><a href="/">LotoSmart · Início</a><section>'''
def page(template,**kw): return render_template_string(PAGE+template+'</section></html>',**kw)
@app.get('/assinatura')
def subscription():
    u=user()
    if not u: return redirect('/login')
    return page('''<h1>Minha assinatura</h1><p>{{status}}</p><p>Teste gratuito de 72 horas. Pagamento avulso, sem renovação automática.</p>{% for k,v in plans.items() %}<form method="post" action="/pagar/{{k}}"><input type="hidden" name="csrf" value="{{session.csrf}}"><button>{{k}} — R$ {{'%.2f'|format(v[0]/100)}}</button></form>{% endfor %}<form method="post" action="/logout"><input type="hidden" name="csrf" value="{{session.csrf}}"><button>Sair</button></form>''',status='Acesso ativo' if active(u) else 'Acesso bloqueado ou vencido',plans=PLANS)
@app.post('/pagar/<plan>')
def pay(plan):
    u=user()
    if not u or u['blocked'] or plan not in PLANS: abort(403)
    ref=secrets.token_hex(24); baseurl=os.getenv('PUBLIC_URL','').rstrip('/')
    if not baseurl.startswith('https://') or not os.getenv('MP_ACCESS_TOKEN'): return 'Configure Mercado Pago e PUBLIC_URL HTTPS.',503
    with db() as c: c.execute('INSERT INTO orders VALUES (?,?,?)',(ref,u['id'],plan))
    try: pref=mp('/checkout/preferences',{'items':[{'title':'LotoSmart '+plan,'quantity':1,'currency_id':'BRL','unit_price':PLANS[plan][0]/100}],'external_reference':ref,'notification_url':baseurl+'/webhook','back_urls':{'success':baseurl+'/assinatura','failure':baseurl+'/assinatura','pending':baseurl+'/assinatura'}})
    except Exception: return 'Pagamento indisponível.',502
    return redirect(pref['init_point'])
@app.post('/webhook')
def webhook():
    data=request.get_json(silent=True) or {}; pid=str((data.get('data') or {}).get('id',''))
    if not pid.isdigit(): return '',200
    try: payment=mp('/v1/payments/'+pid)
    except Exception: return '',503
    if payment.get('status')!='approved' or payment.get('currency_id')!='BRL': return '',200
    with db() as c:
        order=c.execute('SELECT * FROM orders WHERE id=?',(payment.get('external_reference'),)).fetchone()
        if not order: return '',200
        amount,days=PLANS[order['plan']]
        if round(float(payment.get('transaction_amount',0))*100)!=amount: return '',200
        result=c.execute('INSERT INTO payments VALUES (?,?,?,?) ON CONFLICT(id) DO NOTHING',(pid,order['user_id'],order['plan'],amount))
        if result.rowcount: c.execute('UPDATE users SET paid_until=CASE WHEN paid_until>? THEN paid_until ELSE ? END+? WHERE id=?',(int(time.time()),int(time.time()),days*86400,order['user_id']))
    return '',200
@app.route('/admin',methods=['GET','POST'])
def administration():
    if not admin(user()): abort(403)
    with db() as c:
        if request.method=='POST': c.execute('UPDATE users SET blocked=? WHERE id=?',(int(request.form['blocked'])==1,int(request.form['id'])))
        users=c.execute('SELECT * FROM users ORDER BY id DESC').fetchall(); payments=c.execute('SELECT * FROM payments').fetchall()
    return page('''<h1>Administração</h1><p>{{users|length}} usuários · Receita registrada R$ {{'%.2f'|format(total/100)}}</p><table><tr><th>E-mail</th><th>Status</th><th>Ação</th></tr>{% for u in users %}<tr><td>{{u.email}}</td><td>{{'Bloqueado' if u.blocked else 'Ativo' if active(u) else 'Vencido'}}</td><td><form method="post"><input type="hidden" name="csrf" value="{{session.csrf}}"><input type="hidden" name="id" value="{{u.id}}"><button name="blocked" value="{{0 if u.blocked else 1}}">{{'Desbloquear' if u.blocked else 'Bloquear'}}</button></form></td></tr>{% endfor %}</table>''',users=users,total=sum(p['amount'] for p in payments),active=active)
@app.route('/estatisticas',methods=['GET','POST'])
def stats():
    if not active(user()): return redirect('/assinatura')
    mode=request.values.get('mode','Mega-Sena'); endpoints=dict(zip(MODES,['megasena','lotofacil','quina','lotomania','duplasena']))
    if mode not in endpoints: abort(400)
    error=''
    if request.method=='POST':
        try:
            contest=request.form.get('contest','').strip(); suffix='/'+str(int(contest)) if contest else ''
            req=urllib.request.Request('https://servicebus2.caixa.gov.br/portaldeloterias/api/'+endpoints[mode]+suffix,headers={'User-Agent':'LotoSmart/2.0','Accept':'application/json'})
            with urllib.request.urlopen(req,timeout=12) as r: d=json.load(r)
            with db() as c: c.execute('INSERT INTO draws VALUES (?,?,?) ON CONFLICT(mode,contest) DO NOTHING',(mode,int(d['numero']),' '.join(d['listaDezenas'])))
        except Exception: error='Não foi possível consultar a Caixa.'
    with db() as c:
        draws=c.execute('SELECT * FROM draws WHERE mode=? ORDER BY contest DESC',(mode,)).fetchall(); games=c.execute('SELECT * FROM games WHERE mode=? AND user_id=? ORDER BY id DESC LIMIT 100',(mode,session['uid'])).fetchall()
    freq=Counter(n for d in draws for n in d['numbers'].split()); latest=set(draws[0]['numbers'].split()) if draws else set()
    return page('''<h1>Resultados e estatísticas</h1><form method="post"><input type="hidden" name="csrf" value="{{session.csrf}}"><select name="mode">{% for m in modes %}<option {% if m==mode %}selected{% endif %}>{{m}}</option>{% endfor %}</select><input name="contest" placeholder="Concurso (vazio = último)"><button>Consultar Caixa</button></form><p>{{error}}</p><p>{{draws|length}} concursos importados. Dupla Sena: primeiro sorteio.</p>{% for d in draws[:10] %}<p>{{d.contest}}: {{d.numbers}}</p>{% endfor %}<h2>Frequências observadas</h2><p>{% for n,k in freq %}{{n}}: {{k}} · {% endfor %}</p><h2>Conferência com último concurso importado</h2>{% if draws %}{% for g,h in checks %}<p>{{g}} — {{h}} coincidências</p>{% endfor %}{% endif %}<p>Frequência histórica não prevê resultados futuros.</p>''',modes=MODES,mode=mode,error=error,draws=draws,freq=freq.most_common(),checks=[(g['numbers'],len(latest&set(g['numbers'].split()))) for g in games])
@app.get('/exportar/<kind>')
def export(kind):
    if not active(user()): abort(403)
    with db() as c: rows=c.execute('SELECT * FROM games WHERE user_id=? ORDER BY id DESC LIMIT 5000',(session['uid'],)).fetchall()
    out=io.BytesIO()
    if kind=='xlsx':
        from openpyxl import Workbook
        w=Workbook(); ws=w.active; ws.append(['Modalidade','Dezenas','Data']); [ws.append([r['mode'],r['numbers'],r['created']]) for r in rows]; w.save(out)
    elif kind=='pdf':
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet
        style=getSampleStyleSheet(); SimpleDocTemplate(out).build([Paragraph('LotoSmart - Histórico',style['Title'])]+[Paragraph(r['mode']+' — '+r['numbers'],style['Normal']) for r in rows])
    else: abort(404)
    out.seek(0); return send_file(out,download_name='lotosmart.'+kind,as_attachment=True)
@app.route('/recuperar',methods=['GET','POST'])
def recover():
    if request.method=='POST':
        import smtplib, hashlib
        from email.message import EmailMessage
        email=request.form.get('email','').strip().lower()
        with db() as c:
            u=c.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
            if u and os.getenv('SMTP_HOST') and os.getenv('PUBLIC_URL'):
                token=secrets.token_urlsafe(32); c.execute('INSERT INTO resets VALUES (?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),u['id'],int(time.time())+1800)); msg=EmailMessage(); msg['Subject']='LotoSmart - redefinir senha'; msg['From']=os.environ['SMTP_USER']; msg['To']=email; msg.set_content(os.environ['PUBLIC_URL'].rstrip('/')+'/redefinir/'+token)
                try:
                    with smtplib.SMTP(os.environ['SMTP_HOST'],int(os.getenv('SMTP_PORT','587')),timeout=10) as smtp: smtp.starttls(); smtp.login(os.environ['SMTP_USER'],os.environ['SMTP_PASSWORD']); smtp.send_message(msg)
                except Exception: app.logger.warning('Falha SMTP')
        return page('<p>Se a conta existir e o envio estiver configurado, você receberá um link.</p>')
    return page('<h1>Recuperar senha</h1><form method="post"><input type="hidden" name="csrf" value="{{session.csrf}}"><input type="email" name="email" required><button>Enviar link</button></form>')
@app.route('/redefinir/<token>',methods=['GET','POST'])
def reset(token):
    import hashlib
    key=hashlib.sha256(token.encode()).hexdigest()
    with db() as c:
        r=c.execute('SELECT * FROM resets WHERE token=?',(key,)).fetchone()
        if not r or r['expires']<time.time(): abort(404)
        if request.method=='POST':
            pw=request.form.get('password','')
            if not 8<=len(pw)<=128: abort(400)
            if c.execute('DELETE FROM resets WHERE token=?',(key,)).rowcount: c.execute('UPDATE users SET password=? WHERE id=?',(generate_password_hash(pw),r['user_id']))
            return redirect('/login')
    return page('<h1>Nova senha</h1><form method="post"><input type="hidden" name="csrf" value="{{session.csrf}}"><input type="password" name="password" minlength="8" required><button>Salvar</button></form>')
if __name__=='__main__': app.run(host='127.0.0.1',port=5000)
