import asyncio, json, os, random, threading, time
import requests
from requests.exceptions import RequestException
from pathlib import Path
import vk_api
from dotenv import load_dotenv
from vk_api.bot_longpoll import VkBotEventType, VkBotLongPoll

load_dotenv()
TOKEN=os.getenv('VK_GROUP_TOKEN','').strip(); GROUP_ID_RAW=os.getenv('VK_GROUP_ID','').strip(); ADMIN_IDS_RAW=os.getenv('ADMIN_IDS','').strip()
GOAL=1_000_000; STATE_FILE=Path(os.getenv('STATE_FILE') or 'data/state.json'); QUEUE_MAXSIZE=1000
MILESTONES=(50_000, *range(100_000, GOAL+1, 100_000))
MILESTONE_DIR=Path(__file__).resolve().parent / 'assets' / 'milestones'
MILESTONE_RETRY_SECONDS=30
HELP='''🧵 МИЛЛИОН КРЕСТИКОВ\n\nКоманда для всех:\n/add 350 — добавить крестики в общую копилку\n\nКоманды администратора:\n/progress — показать общий прогресс\n/help — показать справку\n/sub 350 — вычесть крестики\n/set 1500 — установить общий счёт\n\nБот не ведёт личную статистику участников. Открытки выдаются автоматически при достижении 50 000 и каждой следующей сотни тысяч крестиков.'''

def admins(raw):
    out=set()
    for x in raw.split(','):
        if x.strip(): out.add(int(x.strip()))
    return out

def config():
    if not TOKEN or not GROUP_ID_RAW: raise RuntimeError('Заполните VK_GROUP_TOKEN и VK_GROUP_ID в .env')
    return int(GROUP_ID_RAW), admins(ADMIN_IDS_RAW)

def read_state():
    if not STATE_FILE.exists():
        return {'total': 0, 'milestone_high_water': 0, 'pending_milestones': []}
    try:
        state=json.loads(STATE_FILE.read_text(encoding='utf-8'))
        state['total']=max(0,int(state.get('total',0)))
        # Old state.json contains only total. Never announce past milestones.
        state['milestone_high_water']=max(state['total'],int(state.get('milestone_high_water',state['total'])))
        state.setdefault('pending_milestones',[])
        if not isinstance(state['pending_milestones'],list):
            raise ValueError('pending_milestones')
        return state
    except Exception as e:
        raise RuntimeError('Некорректный state.json') from e

def write_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp=STATE_FILE.with_suffix('.tmp')
    with tmp.open('w',encoding='utf-8') as f:
        json.dump(state,f,ensure_ascii=False,indent=2)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(STATE_FILE)

def load_total():
    state=read_state()
    if not STATE_FILE.exists():
        write_state(state)
    return state['total']

def save_total(n):
    state=read_state()
    state['total']=max(0,int(n))
    # Manual corrections never replay or silently queue old postcards.
    state['milestone_high_water']=max(state['milestone_high_water'],state['total'])
    write_state(state)

def change_total(delta,peer=None):
    state=read_state()
    n=max(0,state['total']+delta)
    if delta>0 and peer is not None:
        for threshold in MILESTONES:
            if state['milestone_high_water']<threshold<=n:
                state['pending_milestones'].append({
                    'threshold':threshold,
                    'peer':peer,
                    'random_id':random.randint(1,2147483647),
                })
    state['total']=n
    state['milestone_high_water']=max(state['milestone_high_water'],n)
    # Counter and pending notifications are committed together.
    write_state(state)
    return n

def set_total(n):
    n=max(0,n)
    save_total(n)
    return n

def fmt(n): return f'{n:,}'.replace(',',' ')

def bar(n,w=20):
    f=round(min(max(n/GOAL,0),1)*w); return '█'*f+'░'*(w-f)

def progress(n):
    p=min(n/GOAL*100,100); r=max(GOAL-n,0)
    s=f'🧵 МИЛЛИОН КРЕСТИКОВ\n\n{bar(n)}\nСобрано: {fmt(n)} / {fmt(GOAL)}\nПрогресс: {p:.2f}%\n'
    return s+('\n🏆 МИЛЛИОН СОБРАН! Мы сделали это! 🪡✨' if n>=GOAL else f'\nОсталось: {fmt(r)} крестиков 🪡')

def nonneg(s):
    s=s.strip().replace(' ','')
    return int(s) if s.isdigit() else None

def positive(s):
    n=nonneg(s); return n if n and n>0 else None

async def send(vk,peer,text):
    await asyncio.to_thread(vk.messages.send,peer_id=peer,message=text,random_id=random.randint(1,2147483647))

async def process(vk,m,admins_set):
    sender=m.get('from_id'); peer=m.get('peer_id'); text=(m.get('text') or '').strip()
    if not isinstance(peer,int) or not text: return
    parts=text.split(maxsplit=1); cmd=parts[0].lower(); arg=parts[1] if len(parts)>1 else ''
    if cmd in ('/help','/progress','/sub','/set') and sender not in admins_set:
        await send(vk,peer,'Эта команда доступна только администратору. Чтобы внести крестики, отправьте /add и число, например /add 350.'); return
    if cmd=='/help': await send(vk,peer,HELP); return
    if cmd=='/progress': await send(vk,peer,progress(await asyncio.to_thread(load_total))); return
    if cmd=='/add':
        n=positive(arg)
        if n is None: await send(vk,peer,'Укажите положительное целое число.\nНапример: /add 350'); return
        total=await asyncio.to_thread(change_total,n,peer); await send(vk,peer,f'🪡 В общую копилку добавлено {fmt(n)} крестиков!\n\n{progress(total)}\n\nЕсли у вас возникнут вопросы, обратитесь к администраторам группы.'); return
    if cmd in ('/sub','/set'):
        n=positive(arg) if cmd=='/sub' else nonneg(arg)
        if n is None: await send(vk,peer,'Укажите целое неотрицательное число.'); return
        total=await asyncio.to_thread(change_total,-n) if cmd=='/sub' else await asyncio.to_thread(set_total,n)
        await send(vk,peer,f'🔧 {"Вычтено: "+fmt(n) if cmd=="/sub" else "Общий счёт установлен на "+fmt(total)}.\n\n{progress(total)}')

def upload_milestone(vk,threshold,peer):
    path=MILESTONE_DIR / f'{threshold}.jpg'
    url=vk.photos.getMessagesUploadServer(peer_id=peer)['upload_url']
    with path.open('rb') as photo:
        response=requests.post(url,files={'photo':photo},timeout=(5,20))
        response.raise_for_status()
        data=response.json()
    saved=vk.photos.saveMessagesPhoto(photo=data['photo'],server=data['server'],hash=data['hash'])[0]
    attachment=f"photo{saved['owner_id']}_{saved['id']}"
    if saved.get('access_key'):
        attachment+='_'+saved['access_key']
    return attachment

def deliver_next_milestone(vk):
    """Retry only the postcard, never the counter mutation. One worker owns state."""
    state=read_state()
    pending=state['pending_milestones']
    if not pending:
        return False
    item=pending[0]
    threshold=item['threshold']
    if not item.get('attachment'):
        item['attachment']=upload_milestone(vk,threshold,item['peer'])
        # Persist attachment and random_id before sending, including across restart.
        write_state(state)
    caption=(
        '🏆 МИЛЛИОН КРЕСТИКОВ СОБРАН! Спасибо каждому! 🪡✨'
        if threshold==GOAL else
        f'🎉 Новый рубеж Вышилиона: {fmt(threshold)} крестиков! Каждый крестик важен. 🪡'
    )
    vk.messages.send(peer_id=item['peer'],message=caption,
                     attachment=item['attachment'],random_id=item['random_id'])
    pending.pop(0)
    write_state(state)
    return True

def reader(loop,queue,gid):
    poll = None
    delay = 1
    was_connected = False
    while True:
        try:
            if poll is None:
                poll = VkBotLongPoll(vk_api.VkApi(token=TOKEN), gid)
            events = poll.check()
        except (RequestException, vk_api.exceptions.ApiHttpError) as exc:
            # Keep the same Long Poll cursor when a request times out.
            print(f'Связь с ВК прервалась ({type(exc).__name__}). Повтор через {delay} сек.')
            was_connected = False
            time.sleep(delay)
            delay = min(delay * 2, 30)
            continue
        except vk_api.exceptions.ApiError as exc:
            if exc.code not in (6, 9, 10):
                print(f'ВК отклонил подключение (код {exc.code}).')
                return
            print(f'Временная ошибка ВК (код {exc.code}). Повтор через {delay} сек.')
            was_connected = False
            time.sleep(delay)
            delay = min(delay * 2, 30)
            continue
        except Exception as exc:
            print(f'Не удалось читать сообщения ВК ({type(exc).__name__}).')
            return
        if not was_connected:
            print('Связь с ВК установлена. Бот принимает сообщения.')
            was_connected = True
        delay = 1
        for event in events:
            if event.type == VkBotEventType.MESSAGE_NEW:
                try:
                    asyncio.run_coroutine_threadsafe(queue.put(event.obj.message), loop).result()
                except Exception as exc:
                    print(f'Не удалось передать сообщение в очередь ({type(exc).__name__}).')
                    return

async def worker(queue,vk,admins_set):
    # The same serial worker owns state and sends milestones; no concurrent writes.
    # A quiet chat must not prevent a pending postcard from being retried.
    next_attempt=0.0
    while True:
        try:
            m=await asyncio.wait_for(queue.get(),timeout=0.5)
        except asyncio.TimeoutError:
            pass
        else:
            try: await process(vk,m,admins_set)
            except Exception as e: print(f'Ошибка обработки: {type(e).__name__}')
            finally: queue.task_done()
        now=time.monotonic()
        if now>=next_attempt:
            try:
                delivered=await asyncio.to_thread(deliver_next_milestone,vk)
                next_attempt=time.monotonic()+(0 if delivered else 0.5)
            except Exception as e:
                print(f'Не отправлена открытка Вышилиона ({type(e).__name__}); повтор через {MILESTONE_RETRY_SECONDS} сек.')
                next_attempt=time.monotonic()+MILESTONE_RETRY_SECONDS

async def main():
    gid,admins_set=config(); vk=vk_api.VkApi(token=TOKEN).get_api(); q=asyncio.Queue(maxsize=QUEUE_MAXSIZE); loop=asyncio.get_running_loop()
    w=asyncio.create_task(worker(q,vk,admins_set)); t=threading.Thread(target=reader,args=(loop,q,gid),daemon=True); t.start()
    print(f'Бот запущен. Очередь: {QUEUE_MAXSIZE}. Прогресс и очередь открыток хранятся в state.json')
    try:
        while t.is_alive() and not w.done():
            await asyncio.sleep(1)
        raise RuntimeError('Бот перестал принимать или обрабатывать сообщения; Docker перезапустит его.')
    finally: w.cancel(); await asyncio.gather(w,return_exceptions=True)

if __name__=='__main__': asyncio.run(main())
