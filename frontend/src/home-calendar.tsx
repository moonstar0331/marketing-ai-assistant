import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { draftStates, type DraftState } from './editorial-types';

export type WorkDate = { date: string; title: string; kind: string; campaign_id: string; draft_id?: string; state?: DraftState; timestamp?: string };

const weekdays = ['일', '월', '화', '수', '목', '금', '토'];
const displayMonth = new Intl.DateTimeFormat('ko-KR', { year: 'numeric', month: 'long' });
const displayDate = new Intl.DateTimeFormat('ko-KR', { month: 'long', day: 'numeric', weekday: 'long' });
const categories: Record<string, string> = { 출시: 'launch', '자료 마감': 'deadline', '검토 예정': 'review', '내보낸 편집본': 'record', '게시 확인': 'record', '게시 실패': 'record' };
const filters = [
  { key: 'launch', label: '출시' }, { key: 'deadline', label: '자료 마감' },
  { key: 'review', label: '검토 예정' }, { key: 'record', label: '게시·내보내기' },
];

function dateFromKey(date: string) { return new Date(`${date}T12:00:00`); }

export function localDate(date = new Date()) {
  return [date.getFullYear(), date.getMonth() + 1, date.getDate()].map(value => String(value).padStart(2, '0')).join('-');
}

function moveMonth(date: Date, amount: number) {
  const first = new Date(date.getFullYear(), date.getMonth() + amount, 1, 12);
  const end = new Date(first.getFullYear(), first.getMonth() + 1, 0, 12).getDate();
  first.setDate(Math.min(date.getDate(), end));
  return first;
}

function monthWeeks(date: Date) {
  const year = date.getFullYear();
  const month = date.getMonth();
  const start = new Date(year, month, 1, 12).getDay();
  const size = Math.ceil((start + new Date(year, month + 1, 0, 12).getDate()) / 7);
  return Array.from({ length: size }, (_, row) => weekdays.map((_, column) => new Date(year, month, row * 7 + column + 1 - start, 12)));
}

function eventKey(item: WorkDate) { return `${item.campaign_id}-${item.draft_id ?? ''}-${item.kind}-${item.date}`; }

export function HomeCalendar({ dates, today, campaignTitles, eventLink }: {
  dates: WorkDate[]; today: string; campaignTitles: Record<string, string>; eventLink: (item: WorkDate) => string;
}) {
  const [selected, setSelected] = useState(today);
  const [visible, setVisible] = useState(() => new Set(filters.map(filter => filter.key)));
  const calendar = useRef<HTMLTableElement>(null);
  const restoreFocus = useRef(false);
  const date = dateFromKey(selected);
  const monthTitle = displayMonth.format(date);
  const grouped = useMemo(() => {
    const result = new Map<string, WorkDate[]>();
    for (const item of dates) {
      if (!visible.has(categories[item.kind] ?? 'record')) continue;
      const timestamp = item.timestamp ? new Date(item.timestamp) : null;
      const key = timestamp && Number.isFinite(timestamp.getTime()) ? localDate(timestamp) : item.date;
      const day = result.get(key);
      if (day) day.push(item);
      else result.set(key, [item]);
    }
    return result;
  }, [dates, visible]);
  const entries = grouped.get(selected) ?? [];
  const upcoming = [...grouped].filter(([day]) => day > today).sort(([a], [b]) => a.localeCompare(b)).flatMap(([day, events]) =>
    events.filter(item => categories[item.kind] !== 'record').map(item => ({ day, item }))).slice(0, 5);

  useEffect(() => {
    if (restoreFocus.current) {
      calendar.current?.querySelector<HTMLButtonElement>('button[aria-pressed="true"]')?.focus();
      restoreFocus.current = false;
    }
  }, [selected]);

  function navigate(event: KeyboardEvent<HTMLButtonElement>, day: Date) {
    const offsets: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7,
      Home: -day.getDay(), End: 6 - day.getDay() };
    const offset = offsets[event.key];
    if (offset === undefined && event.key !== 'PageUp' && event.key !== 'PageDown') return;
    event.preventDefault();
    if (offset === 0) return;
    const target = offset === undefined ? moveMonth(day, event.key === 'PageUp' ? -1 : 1)
      : new Date(day.getFullYear(), day.getMonth(), day.getDate() + offset, 12);
    restoreFocus.current = true;
    setSelected(localDate(target));
  }

  return <section className="home-calendar" aria-labelledby="schedule-title">
    <div className="section-heading calendar-toolbar">
      <div><h2 id="schedule-title">일정 캘린더</h2><p className="calendar-month" aria-live="polite">{monthTitle}</p></div>
      <div className="calendar-navigation">
        <button className="ghost" type="button" aria-label="이전 달" onClick={() => setSelected(localDate(moveMonth(date, -1)))}>‹</button>
        <button className="ghost" type="button" onClick={() => setSelected(today)}>오늘</button>
        <button className="ghost" type="button" aria-label="다음 달" onClick={() => setSelected(localDate(moveMonth(date, 1)))}>›</button>
      </div>
    </div>
    <div className="calendar-filters" role="group" aria-label="일정 유형">
      {filters.map(filter => <button key={filter.key} type="button" className="ghost" aria-pressed={visible.has(filter.key)}
        onClick={() => setVisible(current => {
          const next = new Set(current);
          if (next.has(filter.key)) next.delete(filter.key); else next.add(filter.key);
          return next;
        })}>
        <span className="calendar-dot" data-kind={filter.key} aria-hidden="true" />{filter.label}
      </button>)}
    </div>
    <div className="calendar-layout">
      <table className="calendar-grid" aria-label={`${monthTitle} 일정`} ref={calendar}>
        <thead><tr>{weekdays.map(day => <th scope="col" key={day}>{day}</th>)}</tr></thead>
        <tbody>{monthWeeks(date).map(week => <tr key={localDate(week[0])}>{week.map(day => {
          const key = localDate(day);
          const events = grouped.get(key) ?? [];
          return <td key={key} className={day.getMonth() === date.getMonth() ? undefined : 'other-month'}>
            <button type="button" className="calendar-day" aria-current={key === today ? 'date' : undefined}
              aria-pressed={key === selected} tabIndex={key === selected ? 0 : -1}
              aria-label={`${displayDate.format(day)}${key === today ? ', 오늘' : ''}${events.length ? `, 일정 ${events.length}건` : ''}`}
              onClick={() => setSelected(key)} onKeyDown={event => navigate(event, day)}>
              <span className="calendar-number">{day.getDate()}</span>
              <span className="calendar-day-events" aria-hidden="true">{events.slice(0, 2).map(item => <span key={eventKey(item)}
                className="calendar-event" data-kind={categories[item.kind] ?? 'record'}>{item.title}</span>)}
                {events.length > 2 && <small>+{events.length - 2}</small>}
              </span>
            </button>
          </td>;
        })}</tr>)}</tbody>
      </table>
      <aside className="calendar-agenda" aria-labelledby="calendar-agenda-title">
        <h3 id="calendar-agenda-title" aria-live="polite">{displayDate.format(date)}{selected === today && ' · 오늘'}</h3>
        {entries.length ? <ul className="plain-list">{entries.map(item => <li className="work-list-row" key={eventKey(item)}>
          <a href={eventLink(item)}><small className="agenda-kind"><span className="calendar-dot" aria-hidden="true" data-kind={categories[item.kind] ?? 'record'} />
            {item.kind}{item.state && ` · ${draftStates[item.state]}`}</small>
            <strong>{item.title}</strong>{item.draft_id && <small>{campaignTitles[item.campaign_id]}</small>}
          </a>
        </li>)}</ul> : <p className="subtle">표시할 일정이 없습니다.</p>}
        {upcoming.length > 0 && <details className="spaced"><summary>다가오는 일정</summary>
          <ul className="plain-list">{upcoming.map(({ day, item }) => <li className="work-list-row" key={eventKey(item)}>
            <a href={eventLink(item)}><strong>{item.title}</strong><small>{displayDate.format(dateFromKey(day))} · {item.kind}</small></a>
          </li>)}</ul>
        </details>}
      </aside>
    </div>
  </section>;
}
