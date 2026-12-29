import asyncio, json, os, random, threading, time
from requests.exceptions import RequestException
from pathlib import Path
import vk_api
from dotenv import load_dotenv
from vk_api.bot_longpoll import VkBotEventType, VkBotLongPoll

load_dotenv()
TOKEN=os.getenv('VK_GROUP_TOKEN','').strip(); GROUP_ID_RAW=os.getenv('VK_GROUP_ID','').strip(); ADMIN_IDS_RAW=os.getenv('ADMIN_IDS','').strip()
GOAL=1_000_000; STATE_FILE=Path(os.getenv('STATE_FILE') or 'data/state.json'); QUEUE_MAXSIZE=1000
HELP='''🧵 МИЛЛИОН КРЕСТИКОВ\n\nКоманда для всех:\n/add 350 — добавить крестики в общую копилку\n\nКоманды администратора:\n/progress — показать общий прогресс\n/help — показать справку\n/sub 350 — вычесть крестики\n/set 1500 — установить общий счёт\n\nБот не ведёт личную статистику участников и не сохраняет данные игроков.'''

def admins(raw):
    out=set()
    for x in raw.split(','):
        if x.strip(): out.add(int(x.strip()))
    return out

def config():
    if not TOKEN or not GROUP_ID_RAW: raise RuntimeError('Заполните VK_GROUP_TOKEN и VK_GROUP_ID в .env')
    return int(GROUP_ID_RAW), admins(ADMIN_IDS_RAW)

def load_total():
    if not STATE_FILE.exists(): save_total(0); return 0
    try: return max(0,int(json.loads(STATE_FILE.read_text(encoding='utf-8')).get('total',0)))
    except Exception as e: raise RuntimeError('Некорректный state.json') from e

def save_total(n):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp=STATE_FILE.with_suffix('.tmp'); tmp.write_text(json.dumps({'total':int(n)},ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(STATE_FILE)

def change_total(delta):
    n=max(0,load_total()+delta); save_total(n); return n

def set_total(n): n=max(0,n); save_total(n); return n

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
        total=await asyncio.to_thread(change_total,n); await send(vk,peer,f'🪡 В общую копилку добавлено {fmt(n)} крестиков!\n\n{progress(total)}\n\nЕсли у вас возникнут вопросы, обратитесь к администраторам группы.'); return
    if cmd in ('/sub','/set'):
        n=positive(arg) if cmd=='/sub' else nonneg(arg)
        if n is None: await send(vk,peer,'Укажите целое неотрицательное число.'); return
        total=await asyncio.to_thread(change_total,-n) if cmd=='/sub' else await asyncio.to_thread(set_total,n)
        await send(vk,peer,f'🔧 {"Вычтено: "+fmt(n) if cmd=="/sub" else "Общий счёт установлен на "+fmt(total)}.\n\n{progress(total)}')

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
    while True:
        m=await queue.get()
        try: await process(vk,m,admins_set)
        except Exception as e: print(f'Ошибка обработки: {type(e).__name__}')
        finally: queue.task_done()

async def main():
    gid,admins_set=config(); vk=vk_api.VkApi(token=TOKEN).get_api(); q=asyncio.Queue(maxsize=QUEUE_MAXSIZE); loop=asyncio.get_running_loop()
    w=asyncio.create_task(worker(q,vk,admins_set)); t=threading.Thread(target=reader,args=(loop,q,gid),daemon=True); t.start()
    print(f'Бот запущен. Очередь: {QUEUE_MAXSIZE}. Хранится только state.json')
    try:
        while t.is_alive() and not w.done():
            await asyncio.sleep(1)
        raise RuntimeError('Бот перестал принимать или обрабатывать сообщения; Docker перезапустит его.')
    finally: w.cancel(); await asyncio.gather(w,return_exceptions=True)

if __name__=='__main__': asyncio.run(main())
