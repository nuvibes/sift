import type { components } from '$lib/api/schema';
import { api, ApiError } from '$lib/api/client';
import { jobChanges, settingChanges, WalkingPace } from '$lib/library/changes.svelte';
import { saveSettings } from '$lib/settings-ui/settings';
import { COPY } from '$lib/settings-ui/ScheduledTasks.search';
import { toasts } from '$lib/shell/toasts.svelte';
import { place, type ToastWords } from '$lib/components/common/toast-pieces';
import { clockHour, timeOfDay } from '$lib/shell/when';

export type TasksView = components['schemas']['Tasks'];
export type TaskView = components['schemas']['TaskView'];
export type TaskStarted = components['schemas']['TaskStarted'];

export type At = 'now' | 'quiet';

export type Only = Partial<Pick<components['schemas']['RunTask'], 'parts' | 'locations' | 'dry'>>;

export const STAGES = ['scan', 'generate', 'identify'] as const;

export const SET_ON: Readonly<Record<string, { section: string; setting: string } | undefined>> = {
	backup: { section: 'backup', setting: 'tasks.backup.when' }
};

export type RanAll = components['schemas']['RanAll'];

const WHEN_QUIET = 'quiet';

type QuietRange = Pick<components['schemas']['QuietHoursView'], 'starts' | 'ends'>;

export function quietRange(quiet: QuietRange): string {
	return COPY.quiet.range(clockHour(quiet.starts), clockHour(quiet.ends));
}

export function whenLabel(
	value: string,
	label: string,
	quiet: QuietRange | null | undefined
): string {
	return value === WHEN_QUIET && quiet ? `${label} (${quietRange(quiet)})` : label;
}

const TASKS = '/tasks';

class TaskList {
	view = $state<TasksView | null>(null);
	failed = $state(false);
	failure = $state<unknown>(null);
	pressing = $state<Record<string, At>>({});

	#asked = false;
	#inFlight: Promise<void> | null = null;
	#again = false;

	get tasks(): TaskView[] {
		return this.view?.tasks ?? [];
	}

	whenLabel(value: string, label: string): string {
		return whenLabel(value, label, this.view?.quiet_hours);
	}

	row(id: string): TaskView | undefined {
		return this.tasks.find((one) => one.id === id);
	}

	get asked(): boolean {
		return this.#asked;
	}

	async ensure(): Promise<void> {
		if (this.#asked) return this.#inFlight ?? undefined;
		await this.load();
	}

	async load(): Promise<void> {
		this.#asked = true;
		if (this.#inFlight) {
			this.#again = true;
			return this.#inFlight;
		}
		this.#inFlight = (async () => {
			try {
				do {
					this.#again = false;
					try {
						this.view = await api.get<TasksView>(TASKS);
						this.failed = false;
					} catch (error) {
						[this.failed, this.failure] = [this.view === null, error];
					}
				} while (this.#again);
			} finally {
				this.#inFlight = null;
			}
		})();
		return this.#inFlight;
	}

	async setWhen(id: string, when: string): Promise<void> {
		const task = this.row(id);
		if (!task || task.when === when) return;
		const before = task.when;
		this.#patch(id, { when });
		try {
			await saveSettings({ [task.when_key]: when });
		} catch (failure) {
			this.#patch(id, { when: before });
			throw failure;
		} finally {
			void this.load();
		}
	}

	async run(id: string, at: At, only: Only = {}): Promise<TaskStarted> {
		this.pressing = { ...this.pressing, [id]: at };
		try {
			const started = await api.post<TaskStarted>(`/tasks/${id}/run`, {
				body: { at, ...only }
			});
			void this.load();
			return started;
		} finally {
			this.pressing = Object.fromEntries(
				Object.entries(this.pressing).filter(([pressed]) => pressed !== id)
			);
		}
	}

	async runAll(tasks: readonly string[]): Promise<RanAll> {
		const ran = await api.post<RanAll>(`${TASKS}/run-all`, { body: { tasks } });
		void this.load();
		return ran;
	}

	#patch(id: string, change: Partial<TaskView>): void {
		if (!this.view) return;
		this.view = {
			...this.view,
			tasks: this.view.tasks.map((one) => (one.id === id ? { ...one, ...change } : one))
		};
	}
}

export const taskList = new TaskList();

const tasksPace = new WalkingPace(() => (taskList.asked ? taskList.load() : undefined));
jobChanges.subscribe(tasksPace);
settingChanges.subscribe(tasksPace);

function startSaid(startsAt: number): string {
	const quiet = taskList.view?.quiet_hours;
	return quiet && quiet.opens_at === startsAt ? clockHour(quiet.starts) : timeOfDay(startsAt);
}

function inActivity(lead: string): ToastWords {
	return [`${lead} `, place('Activity', '/settings/tasks?show=now'), '.'];
}

interface Said {
	words: ToastWords;
	error: boolean;
	queued: boolean;
}

async function press(id: string, at: At, only: Only, row?: string): Promise<Said | null> {
	if (taskList.pressing[id]) return null;
	const says = (words: ToastWords, queued: boolean): Said => ({ words, error: false, queued });
	try {
		const started = await taskList.run(id, at, only);
		const queued = started.job_ids.length > 0;
		if (started.dry) return says(COPY.when.dryStarted, queued);
		if (!queued) return says(COPY.when.nothingToDo, false);
		if (started.paused)
			return says(row ? COPY.when.pausedRow(row) : inActivity(COPY.when.paused), true);
		const named = started.named ?? null;
		const benchmark = started.benchmark_first ?? false;
		const now = row
			? COPY.when.startedRow(row, named, benchmark)
			: inActivity(COPY.when.started(named, benchmark));
		if (named) return says(now, true);
		if (at === 'now' || started.starts_at === null)
			return says(started.on_activity === false ? COPY.when.startedHere : now, true);
		if (started.waits) return says(COPY.when.startsAt(startSaid(started.starts_at)), true);
		return says(COPY.when.startsNow, true);
	} catch (error) {
		const said = error instanceof ApiError && error.detail ? error.detail : COPY.when.cannotRun;
		return { words: said, error: true, queued: false };
	}
}

function show(said: Said): void {
	toasts.show(said.words, said.error ? { tone: 'error' } : {});
}

export async function pressTask(
	id: string,
	at: At,
	only: Only = {},
	row?: string
): Promise<boolean> {
	const said = await press(id, at, only, row);
	if (said === null) return false;
	show(said);
	return said.queued;
}

export async function pressTasks(
	presses: readonly { task: string; parts?: string[] }[],
	at: At
): Promise<boolean> {
	const all: Said[] = [];
	for (const one of presses) {
		const said = await press(one.task, at, one.parts ? { parts: one.parts } : {});
		if (said !== null) all.push(said);
	}
	all.filter((one) => one.error).forEach(show);
	const told = all.find((one) => one.queued) ?? all.find((one) => !one.error);
	if (told) show(told);
	return all.some((one) => one.queued);
}
