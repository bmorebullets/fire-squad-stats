import argparse, json, os, re, urllib.request, urllib.parse, urllib.error
from pathlib import Path
from datetime import date, timedelta
from validate_publication import validate_directory
ROOT=Path(__file__).resolve().parents[1]

def payload(week, test=False):
    validate_directory(ROOT/'reports')
    r=json.loads((ROOT/'reports'/f'weekly_{week}.json').read_text(encoding='utf-8'))
    if r['period_start']!=week or r['minimum_matches']!=20:
        raise ValueError('Unexpected report period or eligibility policy')
    s=r['summary']; c=r.get('team_chemistry',{})
    def safe(v):
        return str(v).replace('@','＠').replace('`','').replace('\n',' ')[:100]
    fields=[{'name':'Overall Clan | Summary','value':f"Active Players: {r['active_players']} | Eligible Players: {r['eligible_players']}\nPlayer Matches: {s['player_rounds']} | Kills: {s['kills']} | Assists: {s['assists']}\nKAD: {s['kad']:.3f} | Average Damage per Match: {s['adr']:.1f}"}]
    for metric,label in [('kad','Raw KAD'),('rounds','Most Active'),('wins','Victory Leaders'),('win_pct','Highest Win Rate'),('kills','Top Eliminators'),('assists','Top Wingmen'),('adr','Heavy Hitters')]:
        players=sorted((p for p in r['players'] if p['eligible'] and p[metric] is not None),key=lambda p:(-p[metric],p['account_id']))[:5]
        lines=[f"{i}. {safe(p['name'])}: {p[metric]:{'.0f' if metric in ('rounds','wins','kills','assists') else '.2f' if metric=='win_pct' else '.1f' if metric=='adr' else '.3f'}}" for i,p in enumerate(players,1)]
        fields.append({'name':'Individual | '+label,'value':'\n'.join(lines) or 'No eligible players'})
    raw=r.get('raw_rankings') or {}
    if raw:
        for key,label in [('highest_raw_kad','Raw MVP'),('extinguisher','Raw Fire Extinguisher')]:
            award=raw.get(key)
            value=f"{safe(award['name'])} | KAD {award['raw_kad']:.3f}" if award else 'No qualifying award available'
            fields.append({'name':'Individual | '+label,'value':value})
    a=r['adjusted_rankings']
    adjusted=sorted((p for p in r['players'] if p['eligible'] and p.get('adjusted_eligible') and p.get('adjusted_kad') is not None),key=lambda p:(-p['adjusted_kad'],p['account_id']))
    complete=len(adjusted)==r['eligible_players'] and bool(adjusted) and a.get('highest_adjusted_kad') is not None and a.get('extinguisher') is not None
    if complete:
        fields.append({'name':'Individual | Adjusted KAD','value':'\n'.join(f"{i}. {safe(p['name'])}: {p['adjusted_kad']:.3f}" for i,p in enumerate(adjusted[:5],1))})
    for key,label in [('highest_adjusted_kad','Adjusted MVP'),('extinguisher','Adjusted Fire Extinguisher')]:
        award=a.get(key)
        value=safe(award['name']) if complete and isinstance(award,dict) and 'name' in award else 'Pending qualifying bot-scan data'
        fields.append({'name':'Individual | '+label,'value':value})
    if c.get('status') == 'available' and c.get('rankings'):
        fields.append({'name':'Clan Team | Results','value':f"Unique matches: {c['unique_matches']} | Confirmed unique wins: {c['confirmed_unique_clan_wins']} | Unresolved: {c['unresolved_matches']}"})
        for size,label in [('2','Pairings'),('3','Trios'),('4','Full FIRE SQUAD Teams')]:
            group=c['rankings'][size]
            for title,rank_key,description in [
                ('Most Active','activity_rank','Top three by shared rounds; win rate breaks ties. Minimum two shared rounds.'),
                ('Highest Win Rate','win_rate_rank','Top three by win rate; shared rounds break ties. Minimum two shared rounds.'),
            ]:
                ranked=sorted((p for p in group['combinations'] if p['eligible'] and p['rounds']>=2 and p.get(rank_key) is not None),key=lambda p:p[rank_key])[:3]
                lines=[]
                for p in ranked:
                    wr=f"{p['win_rate']:.2f}%" if p['win_rate'] is not None else 'Unavailable'
                    lines.append(f"{p[rank_key]}. "+' + '.join(safe(m['name']) for m in p['members'])+f" | {p['rounds']} rounds | {p['wins']} wins | Win Rate {wr} | KAD {p['kad']:.3f}")
                value=description+'\n'+('\n'.join(lines) or 'No eligible combinations with available ranking data')
                fields.append({'name':f'Team Chemistry | {label} | {title}','value':value})
    comparison=ROOT/'reports'/f'comparison_{week}.json'
    if comparison.exists():
        comp=json.loads(comparison.read_text(encoding='utf-8'))
        if comp['current_period']['start']==week:
            lines=[f"{k}: {comp['summary'][k]['change']:{'+.0f' if k in ('player_rounds','kills','assists') else '+.3f' if k=='kad' else '+.1f'}}" for k in ('player_rounds','kills','assists','kad','adr') if comp['summary'][k]['change'] is not None]
            fields.append({'name':'Overall Clan | Week-over-Week Change','value':'\n'.join(lines) or 'Unavailable'})
    comparison_labels = {'player_rounds':'Player Matches','kills':'Kills','assists':'Assists','kad':'KAD','adr':'Average Damage per Match'}
    descriptions = {
        'Overall Clan | Summary': 'Combined recorded player performance; player matches are not unique clan matches.',
        'Individual | Raw KAD': 'Top five by kills, assists and damage per match, before bot penalties.',
        'Individual | Most Active': 'Top five by matches played.',
        'Individual | Victory Leaders': 'Top five by matches won.',
        'Individual | Highest Win Rate': 'Top five by percentage of matches won.',
        'Individual | Top Eliminators': 'Top five by total kills.',
        'Individual | Top Wingmen': 'Top five by total assists.',
        'Individual | Heavy Hitters': 'Top five by average damage per match.',
        'Individual | Adjusted KAD': 'Top five by KAD after applicable FIRE SQUAD bot adjustments.',
        'Individual | Raw MVP': 'Highest qualifying raw KAD.',
        'Individual | Raw Fire Extinguisher': 'Lowest qualifying raw KAD.',
        'Individual | Adjusted MVP': 'Highest qualifying adjusted KAD.',
        'Individual | Adjusted Fire Extinguisher': 'Lowest qualifying adjusted KAD.',
        'Clan Team | Results': 'Unique recorded matches and confirmed clan wins; unresolved results are separate.',
        'Overall Clan | Week-over-Week Change': 'Change in recorded clan player performance from the previous week.',
    }
    for field in fields:
        if field['name'] == 'Overall Clan | Week-over-Week Change':
            field['value'] = '\n'.join(comparison_labels.get(line.split(':',1)[0],line.split(':',1)[0])+':'+line.split(':',1)[1] for line in field['value'].splitlines() if ':' in line) or field['value']
        if field['name'] in descriptions:
            field['value'] = descriptions[field['name']] + '\n' + field['value']
    embed={'title':('TEST | ' if test else '')+'FIRE SQUAD Weekly Stats','description':f"{week} through {r['period_end']} | Eastern Time\n[Live dashboard](https://bmorebullets.github.io/fire-squad-stats/)",'color':16744192,'fields':fields}
    if len(fields)>25 or any(len(f['value'])>1024 for f in fields) or sum(len(f['name'])+len(f['value']) for f in fields)+len(embed['title'])+len(embed['description'])>6000:
        raise ValueError('Discord embed exceeds limits')
    return {'username':'FIRE SQUAD Stats','embeds':[embed],'allowed_mentions':{'parse':[]}}

def attachment_request(body, week):
    import secrets
    from PIL import Image
    from io import BytesIO
    names = ['FIRE_Top5_'+x+'.png' for x in ('Rounds','Wins','WinRate','Kills','Assists','ADR','KAD')]
    fields = {f['name']: f['value'] for f in body['embeds'][0]['fields']}
    if 'Individual | Raw MVP' in fields:
        names += ['FIRE_Raw_MVP.png','FIRE_Raw_Extinguisher.png']
        if 'Individual | Adjusted KAD' in fields:
            names += ['FIRE_Top5_AdjustedKAD.png']
    elif 'Individual | Adjusted KAD' in fields:
        names += ['FIRE_Top5_AdjustedKAD.png','FIRE_MVP.png','FIRE_Extinguisher.png']
    boundary = 'fire-'+secrets.token_hex(24)
    parts=[]; total=0
    body=dict(body)
    body['attachments']=[{'id':i,'filename':name} for i,name in enumerate(names)]
    def part(header, content):
        parts.append(('--'+boundary+'\r\n'+header+'\r\n\r\n').encode()+content+b'\r\n')
    part('Content-Disposition: form-data; name="payload_json"\r\nContent-Type: application/json',json.dumps(body).encode())
    for i,name in enumerate(names):
        path=ROOT/'graphics'/week/name
        if path.is_symlink() or not path.is_file(): raise ValueError('Missing or aliased graphic: '+name)
        with path.open('rb') as f: content=f.read(8*1024*1024+1)
        total+=len(content)
        if not content or len(content)>8*1024*1024 or total>8*1024*1024: raise ValueError('Attachment safety limit exceeded')
        with Image.open(BytesIO(content)) as im:
            if im.format!='PNG' or im.size!=(1080,1350): raise ValueError('Invalid graphic: '+name)
            im.verify()
        part(f'Content-Disposition: form-data; name="files[{i}]"; filename="{name}"\r\nContent-Type: image/png',content)
    print('PASS: Validated',len(names),'PNG attachments;',total,'bytes')
    return b''.join(parts)+('--'+boundary+'--\r\n').encode(), 'multipart/form-data; boundary='+boundary

def send(body, prepared=None):
    url=os.environ.get('DISCORD_WEBHOOK_URL',''); p=urllib.parse.urlsplit(url)
    if p.scheme!='https' or p.netloc!='discord.com' or not re.fullmatch(r'/api/webhooks/[0-9]+/[A-Za-z0-9_-]+',p.path) or p.query or p.fragment:
        raise SystemExit('Invalid webhook configuration')
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs): return None
    data, content_type = prepared if prepared is not None else (json.dumps(body).encode(), 'application/json')
    req=urllib.request.Request(url+'?wait=true',data=data,headers={'Content-Type':content_type,'User-Agent':'FIRE-Squad-Stats'},method='POST')
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=30) as response:
            result=json.loads(response.read(1048576))
            if not re.fullmatch(r'[0-9]+',str(result.get('id',''))): raise ValueError('Missing message ID')
    except urllib.error.HTTPError as e:
        raise SystemExit(f'Discord HTTP {e.code}; reconcile before retrying') from None
    except Exception:
        raise SystemExit('Discord delivery uncertain; reconcile before retrying') from None
    print('PASS: Discord message accepted')

def main():
    p=argparse.ArgumentParser(); p.add_argument('--week-start',required=True); p.add_argument('--test',action='store_true'); p.add_argument('--dry-run',action='store_true'); p.add_argument('--attach-graphics',action='store_true'); args=p.parse_args()
    if date.fromisoformat(args.week_start).weekday()!=0: raise SystemExit('Expected Monday')
    body=payload(args.week_start,args.test)
    prepared=attachment_request(body,args.week_start) if args.attach_graphics else None
    if args.dry_run: print(json.dumps(body,indent=2)); return
    send(body,prepared)
if __name__=='__main__': main()
