"""BetAnalyst — paper simulations only, Lisbon dates."""
import csv, io, json, math, os, threading, time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

TZ = ZoneInfo('Europe/Lisbon')
LEAGUES = dict(P1='Portugal', E0='Inglaterra', SP1='Espanha', D1='Alemanha', I1='Itália', F1='França')
BASE = 'https://football-data.co.uk/'
state = {'loading': True}


def read(path):
    try:
        with urlopen(BASE + path, timeout=14) as res:
            data = res.read(4000000)
        try:
            raw = data.decode('utf-8-sig')
        except UnicodeError:
            raw = data.decode('cp1252', 'replace')
        reader = csv.DictReader(io.StringIO(raw))
        if not {'Date','Div','HomeTeam','AwayTeam'} <= set(reader.fieldnames or []):
            raise ValueError('CSV')
        rows = []
        for r in reader:
            if r.get('Div') not in LEAGUES or not r.get('HomeTeam') or not r.get('AwayTeam'):
                continue
            try:
                date = r['Date'].strip()
                r['day'] = datetime.strptime(date, '%d/%m/%Y' if len(date.split('/')[-1])==4 else '%d/%m/%y').date()
                rows.append(r)
            except (TypeError, AttributeError, ValueError):
                continue
        print(path, len(rows), flush=True)
        return rows
    except Exception as exc:
        print(path, type(exc).__name__, getattr(exc,'code',''), flush=True)
        return []


def poisson(a,b):
    p = [0.,0.,0.]
    for x in range(20):
        for y in range(20):
            p[0 if x>y else 1 if x==y else 2] += a**x*b**y/math.factorial(x)/math.factorial(y)
    return [v/sum(p) for v in p]


class Model:
    def __init__(self):
        self.form = defaultdict(lambda: deque(maxlen=18))
        self.elo = defaultdict(lambda: 1500.)
        self.goals = [15,12,10]

    def learn(self,r):
        h,a = r['HomeTeam'],r['AwayTeam']
        x,y = int(r['FTHG']),int(r['FTAG'])
        self.form[h].append((r['day'],True,x,y))
        self.form[a].append((r['day'],False,y,x))
        change = 20*((1 if x>y else .5 if x==y else 0)-1/(1+10**((self.elo[a]-self.elo[h]-55)/400)))
        self.elo[h]+=change
        self.elo[a]-=change
        self.goals = [self.goals[0]+x,self.goals[1]+y,self.goals[2]+1]

    def predict(self,r):
        h,a = r['HomeTeam'],r['AwayTeam']
        day = r['day']
        def strength(team,home):
            games = [(d,v,s,c) for d,v,s,c in self.form[team] if 0<(day-d).days<=365]
            if len(games)<8 or (day-games[-1][0]).days>90:
                return None
            gf=ga=ef=ea=7.
            for d,v,s,c in games:
                w = .5**((day-d).days/120)*(1 if v==home else .55)
                gf+=w*s
                ga+=w*c
                ef+=w*self.goals[int(not v)]/self.goals[2]
                ea+=w*self.goals[int(v)]/self.goals[2]
            return gf/ef,ga/ea,len(games),(day-games[-1][0]).days
        u,v = strength(h,True),strength(a,False)
        if not u or not v:
            return {}
        tilt = math.exp(max(-.25,min(.25,(self.elo[h]-self.elo[a])/1200)))
        x = min(5,self.goals[0]/self.goals[2]*u[0]*v[1]*tilt)
        y = min(5,self.goals[1]/self.goals[2]*v[0]*u[1]/tilt)
        p = poisson(x,y)
        out = dict(p=p,goals=[round(x,2),round(y,2)],games=[u[2],v[2]],rest=[u[3],v[3]],elo=round(self.elo[h]-self.elo[a]))
        try:
            odds=[float(r['Avg'+i]) for i in 'HDA']
            if not all(1<o<1000 for o in odds):
                return out
            margin=sum(1/o for o in odds)
            if not .95<margin<1.3:
                return out
            market=[1/o/margin for o in odds]
            out.update(odds=odds,market=market)
            for i,o in enumerate(odds):
                if 1.4<=o<=1.6 and p[i]>=.70 and p[i]-1/o>=.05 and p[i]*o>=1.05:
                    out.update(side=i,price=o,ev=p[i]*o-1)
        except (ValueError,TypeError,KeyError):
            pass
        return out


def top(items):
    return sorted((g for g in items if 'ev' in g),key=lambda g:-g['ev'])[:3]


def analyse(now,fixtures,hist):
    today=now.date()
    byday=defaultdict(list)
    upcoming=[]
    errors=[]
    scores=[]
    counts={}
    for code,league in LEAGUES.items():
        model=Model()
        past={}
        for r in hist[code]:
            if r['Div']==code and r['day']<today and all(str(r.get(k)).isdigit() for k in ('FTHG','FTAG')):
                past[r['day'],r['HomeTeam'],r['AwayTeam']]=r
        counts[league]=len(past)
        if not past or (today-max(past)[0]).days>28:
            errors.append(league)
        pending=[]
        for (day,h,a),r in sorted(past.items()):
            if pending and pending[0]['day']<day:
                for old in pending:
                    model.learn(old)
                pending=[]
            pending.append(r)
            if day<today-timedelta(days=365):
                continue
            pred=model.predict(r)
            if 'market' not in pred:
                continue
            x,y=int(r['FTHG']),int(r['FTAG'])
            result=0 if x>y else 1 if x==y else 2
            scores.append([sum((z-(j==result))**2 for j,z in enumerate(pred[k])) for k in ('p','market')])
            if 'side' in pred:
                byday[day].append(dict(pred,day=str(day),home=h,away=a,league=league,score=f'{x}–{y}',profit=pred['price']-1 if pred['side']==result else -1))
        for old in pending:
            model.learn(old)
        seen=set()
        for r in fixtures:
            if r['Div']!=code or not today<=r['day']<=today+timedelta(days=7):
                continue
            key=(r['HomeTeam'],r['AwayTeam'])
            if key in seen:
                continue
            seen.add(key)
            clock=r.get('Time') or ''
            try:
                start=datetime.combine(r['day'],datetime.strptime(clock,'%H:%M').time(),TZ)
            except ValueError:
                start=None
            g=dict(day=str(r['day']),home=key[0],away=key[1],league=league,clock=clock,start=start.isoformat() if start else None)
            if league not in errors:
                g.update(model.predict(r))
            upcoming.append(g)
    bets=[g for day in sorted(byday,reverse=True) for g in top(byday[day])]
    n=len(bets)
    wins=sum(g['profit']>0 for g in bets)
    profit=sum(g['profit'] for g in bets)
    stats=dict(n=n,wins=wins,profit=round(profit,2),tested=len(scores),brier=[round(sum(col)/len(scores),4) for col in zip(*scores)])
    upcoming.sort(key=lambda g:(g['day'],g['clock']))
    # Rank the full slate to avoid replacing selections as matches kick off.
    picks=top([g for g in upcoming if g['day']==str(today) and g['start']]) if not errors else []
    return dict(asof=now.isoformat(),today=str(today),counts=counts,errors=errors,feed=bool(fixtures),
                upcoming=[g for g in upcoming if not g["start"] or g["start"]>now.isoformat()],picks=[g for g in picks if g["start"]>now.isoformat()],history=bets,stats=stats)


def refresh():
    global state
    while True:
        try:
            now=datetime.now(TZ)
            year=now.year-(now.month<7)
            paths=[(c,f'mmz4281/{y%100:02}{(y+1)%100:02}/{c}.csv') for c in LEAGUES for y in range(year-2,year+1)]
            hist=defaultdict(list)
            with ThreadPoolExecutor(3) as pool:
                for (c,path),rows in zip(paths,pool.map(read,[v for c,v in paths])):
                    hist[c].extend(rows)
            result=analyse(datetime.now(TZ),read('fixtures.csv'),hist)
            print('Analysis',result['stats'],result['counts'],'fixtures',len(result['upcoming']),flush=True)
            state=result
        except Exception as exc:
            print('Refresh failed',type(exc).__name__,flush=True)
            state={'failed':True}
        time.sleep(3600)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path=self.path.split('?')[0]
        if path=='/':
            data,kind=Path('index.html').read_bytes(),'text/html'
        elif path in ('/api','/healthz'):
            data,kind=json.dumps(state if path=='/api' else {'ok':True}).encode(),'application/json'
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header('Content-Type',kind+'; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(data)

    def log_message(self,*args):
        pass


if __name__=='__main__':
    threading.Thread(target=refresh,daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8000'))),Handler).serve_forever()
