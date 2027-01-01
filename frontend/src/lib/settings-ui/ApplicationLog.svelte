<script lang="ts">
	/* LIVE: nothing moves it (log lines are written many times a second and announced by nothing; the pane reads them again whenever the narrowing changes) */
	import { onMount, tick } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import NarrowBox from '$lib/components/common/NarrowBox.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { api, ApiError } from '$lib/api/client';
	import { bridge } from '$lib/bridge';
	import { triggerDownload } from '$lib/capture/copy-out';
	import { size } from '$lib/library/facts';
	import { copyText } from '$lib/shell/clipboard';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { dayStarts, logTime, stampForAFileName } from '$lib/shell/when';
	import type { components } from '$lib/api/schema';
	import { COPY, LOG_LEVELS, type LogLevel } from './Logs.search';
	import LogLine, { record, rest } from './LogLine.svelte';
	import { mergeLogs, momentOf, newestFirst, type LogSource, type MarkedLine } from './merged-log';
	import {
		offersServer,
		readServerAppLog,
		readServerDesktop,
		type ServerDesktop
	} from '$lib/desktop/server-shell';
	import { GREYED, momentary } from '$lib/tips/greyed';

	type LogPage = components['schemas']['LogPage'];
	type LogRecord = components['schemas']['LogLine'];

	const LINES = 200;
	const APP_LINES = 500;

	type Level = LogLevel;
	const LEVEL_CHOICES = [...LOG_LEVELS]
		.reverse()
		.map((value) => ({ value, label: COPY.levels[value] }));

	const TYPING_MS = 300;

	const COPIED_FOR = 2000;

	interface Shown {
		lines: MarkedLine[];
		library: LogPage;
		app: LogPage | null;
		asked: string;
	}

	const find = new URLSearchParams(location.search).get('find') ?? '';
	let level = $state<Level>(find === '' ? 'debug' : 'error');
	let words = $state(find);
	let shown = $state<Shown | null>(null);
	let loading = $state(false);
	let refused = $state<string | null>(null);
	let copied = $state(false);
	let copyRefused = $state(false);
	let downloading = $state(false);

	const readsHere = bridge.canReadShellLog();
	let desk = $state<ServerDesktop | null>(null);
	const readsThere = $derived(!readsHere && offersServer(desk));
	const canReadApp = $derived(readsHere || readsThere);
	const appName = $derived(readsThere ? COPY.appThere : COPY.app);

	const narrowed = $derived(level !== 'debug' || words.trim() !== '');
	const lines = $derived(shown?.lines ?? []);
	const drawn = $derived(newestFirst(lines));
	const leftOut = $derived.by((): LogSource | null => {
		if (!shown?.app) return null;
		const kept = (from: LogSource) => lines.filter((one) => one.from === from).length;
		if (kept('app') < (shown.app.lines ?? []).length) return 'app';
		if (kept('library') < (shown.library.lines ?? []).length) return 'library';
		return null;
	});

	const UNPARSED = (raw: string): LogRecord => ({ raw, at: null, level: null, event: null });

	function parsed(raw: string): LogRecord {
		const one = record(raw);
		if (!one) return UNPARSED(raw);
		return {
			raw,
			at: typeof one.timestamp === 'string' ? one.timestamp : null,
			level: typeof one.level === 'string' ? one.level : null,
			event: typeof one.event === 'string' ? one.event : null
		};
	}

	function keeps(raw: string): boolean {
		const floor = LOG_LEVELS.indexOf(level);
		const one = record(raw);
		if (floor > 0) {
			const said = one && typeof one.level === 'string' ? one.level : null;
			const rank = said ? LOG_LEVELS.indexOf(said as LogLevel) : -1;
			if (rank < floor) return false;
		}
		const needle = words.trim().toLocaleLowerCase();
		if (!needle) return true;
		const text = one ? [String(one.event ?? ''), rest(raw)].join('  ') : raw;
		return text.toLocaleLowerCase().includes(needle);
	}

	async function readBoth(most: number): Promise<Shown> {
		const asked = `${level} ${words.trim()}`;
		const [library, app] = await Promise.all([
			fromTheLibrary(most),
			canReadApp ? fromTheApp(most) : Promise.resolve(null)
		]);
		return {
			library,
			app,
			asked,
			lines: mergeLogs(
				{ lines: library.lines ?? [], cut: (library.lines ?? []).length >= most },
				app && { lines: app.lines ?? [], cut: (app.lines ?? []).length >= most }
			)
		};
	}

	async function show() {
		loading = true;
		refused = null;
		try {
			const read = await readBoth(LINES);
			const settle = holdPlace(read.asked);
			shown = read;
			await tick();
			settle();
		} catch (caught) {
			refused = (caught instanceof ApiError && caught.detail) || COPY.cannotLoad;
		} finally {
			loading = false;
		}
	}

	let viewport: HTMLElement | null = null;

	const drawnLines = () => [...(viewport?.querySelectorAll<HTMLElement>('.line') ?? [])];

	function holdPlace(asked: string): () => void {
		const box = viewport;
		if (!box || box.scrollTop < 1 || shown?.asked !== asked) {
			return () => {
				if (viewport) viewport.scrollTop = 0;
			};
		}
		const edge = box.getBoundingClientRect().top;
		const tops = drawnLines().map((line) => line.getBoundingClientRect().top);
		const held = drawn.reduce(
			(found, { line }, index) =>
				momentOf(line) !== null && (found < 0 || tops[index] <= edge) ? index : found,
			-1
		);
		const was = drawn[held];
		return () => {
			const now = was
				? drawn.findIndex(({ line, from }) => from === was.from && line.raw === was.line.raw)
				: -1;
			const line = drawnLines()[now];
			if (!line) box.scrollTop = box.scrollHeight;
			else box.scrollTop += line.getBoundingClientRect().top - tops[held];
		};
	}

	function fromTheLibrary(most: number): Promise<LogPage> {
		return api.get<LogPage>('/logs', {
			query: {
				lines: String(most),
				level: level === 'debug' ? undefined : level,
				search: words.trim() || undefined
			}
		});
	}

	async function fromTheApp(most: number): Promise<LogPage | null> {
		const found = readsHere ? await bridge.shellLog(APP_LINES) : await readServerAppLog(APP_LINES);
		if (found === null) return null;
		const kept = found.lines.filter(keeps).slice(-most);
		return {
			lines: kept.map(parsed),
			path: found.path,
			size_bytes: found.size,
			present: found.present,
			searched_bytes: 0,
			whole: true
		};
	}

	onMount(() => {
		if (readsHere) {
			void show();
			return;
		}
		void readServerDesktop()
			.then((answer) => (desk = answer))
			.finally(() => void show());
	});

	let typing: ReturnType<typeof setTimeout> | undefined;
	function narrowAgain(now = false) {
		clearTimeout(typing);
		if (now) void show();
		else typing = setTimeout(() => void show(), TYPING_MS);
	}

	async function copyShown() {
		copyRefused = false;
		const text = lines.map(({ line }) => line.raw).join('\n');
		if (await copyText(text)) {
			copied = true;
			setTimeout(() => (copied = false), COPIED_FOR);
		} else {
			copyRefused = true;
		}
	}

	function markOf(from: LogSource): string {
		return from === 'library' ? COPY.library : appName;
	}

	async function download() {
		downloading = true;
		const name = COPY.fileName(stampForAFileName(new Date()));
		try {
			if (bridge.canSaveLogArchive()) {
				const made = await bridge.saveLogArchive(name);
				if ('reason' in made) {
					toasts.show(COPY.cannotCreate(made.reason), { tone: 'error' });
					return;
				}
				toasts.show(COPY.savedTo(made.file), { tone: 'success' });
				return;
			}
			const archive = await api.get<Blob>('/logs/archive', { asBlob: true });
			const url = URL.createObjectURL(archive);
			triggerDownload(url, name);
			setTimeout(() => URL.revokeObjectURL(url), 0);
			const folder = await bridge.downloadFolder();
			toasts.show(folder ? COPY.savedTo(folder.path) : COPY.savedInBrowser, { tone: 'success' });
		} catch (error) {
			toasts.show(COPY.cannotDownload, { tone: 'error', failure: error });
		} finally {
			downloading = false;
		}
	}

	function at(line: LogRecord): string {
		const moment = momentOf(line);
		return moment === null ? (line.at ?? '') : logTime(moment);
	}

	const days = $derived(dayStarts(drawn.map(({ line }) => momentOf(line))));
</script>

<div class="log" id="activity.log.lines">
	{#if canReadApp}
		<p class="covers">
			{readsThere ? COPY.bothThereCovers(desk?.machine ?? null) : COPY.bothCovers}
		</p>
	{/if}

	<div class="doing">
		<div class="asks">
			<Tooltip label={COPY.levelHelp}>
				<span>
					<Select
						label={COPY.level}
						value={level}
						options={LEVEL_CHOICES}
						onValueChange={(next) => {
							level = next as Level;
							narrowAgain(true);
						}}
					/>
				</span>
			</Tooltip>
			<div class="words">
				<NarrowBox
					bind:value={words}
					size="medium"
					label={COPY.narrow}
					oninput={() => narrowAgain()}
				/>
			</div>
		</div>
		<Button
			tone="secondary"
			icon="cached"
			onclick={() => narrowAgain(true)}
			disabled={momentary(loading)}
		>
			{COPY.refresh}
		</Button>
		<Hint onlyWhy heading={COPY.copy} sentence={lines.length > 0 ? '' : GREYED.noLines}>
			<Button
				tone="secondary"
				icon="content_copy"
				onclick={() => void copyShown()}
				disabled={lines.length === 0}
			>
				{copied ? COPY.copied : COPY.copy}
			</Button>
		</Hint>
		<div class="download">
			<Button tone="secondary" icon="download" onclick={() => void download()} busy={downloading}>
				{downloading ? COPY.creating : COPY.download}
			</Button>
			<span class="trailer">{COPY.downloadTrailer}</span>
		</div>
		{#if loading}<Spinner size={16} />{/if}
	</div>

	{#if shown}
		<p class="where">
			<span>
				{COPY.where(COPY.library, size(shown.library.size_bytes) ?? '', shown.library.path)}
			</span>
			{#if shown.app}
				<span>{COPY.where(appName, size(shown.app.size_bytes) ?? '', shown.app.path)}</span>
			{/if}
		</p>
	{/if}

	{#if copyRefused}
		<Note tone="caution">{COPY.blocked}</Note>
	{/if}
	{#if shown && narrowed && !shown.library.whole && (shown.library.lines ?? []).length < LINES}
		<p class="covers">{COPY.partly(size(shown.library.searched_bytes) ?? '0 B')}</p>
	{/if}
	{#if leftOut}
		<p class="covers">{COPY.olderLeftOut(markOf(leftOut))}</p>
	{/if}
	{#if shown?.app && narrowed}
		<p class="covers">{COPY.appNarrowed(appName)}</p>
	{/if}

	{#if refused}
		<Problem message={refused} />
	{:else if shown && lines.length === 0}
		{#if narrowed}
			<Empty scope="block" icon="checklist">{COPY.noMatch}</Empty>
		{:else}
			<Empty scope="block" icon="checklist">{COPY.empty}</Empty>
		{/if}
	{:else if shown}
		<div class="lines">
			<Scroller onviewport={(element) => (viewport = element)}>
				{#each drawn as { line, from }, index (index)}
					{#if days[index]}
						<div class="day"><SectionHeading band level={3}>{days[index]}</SectionHeading></div>
					{/if}
					<LogLine {line} at={at(line)} from={canReadApp ? markOf(from) : undefined} />
				{/each}
			</Scroller>
		</div>
	{/if}
</div>

<style>
	.log {
		display: grid;
		gap: var(--space-3);
	}

	.covers {
		margin: 0;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.asks {
		display: flex;
		flex: 1 1 auto;
		align-items: center;
		gap: var(--space-2);
	}

	.words {
		flex: 1 1 auto;
		min-inline-size: 0;
	}

	.doing {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-start;
		gap: var(--space-3);
	}

	.download {
		display: grid;
		justify-items: start;
		gap: var(--space-1);
	}

	.trailer,
	.where {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.where {
		display: grid;
		gap: var(--space-1);
		margin: 0;
	}

	.lines {
		--day-band: 2rem;
		block-size: var(--settings-list-cap);
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-md);
		background: var(--sift-surface-2);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.lines {
			block-size: calc(
				100dvh - var(--safe-top) - var(--safe-bottom) - var(--space-4) - 2 * var(--touch-target)
			);
		}

		.covers,
		.where {
			order: 1;
		}
	}

	.lines :global([data-scroll-area-viewport]) {
		overflow-anchor: none;
		scroll-snap-type: y proximity;
		scroll-padding-block-start: var(--day-band);
	}

	.day {
		position: sticky;
		z-index: 1;
		inset-block-start: 0;
		display: flex;
		align-items: flex-end;
		box-sizing: border-box;
		min-block-size: var(--day-band);
		padding: var(--space-2) var(--space-3) var(--space-1);
		background: var(--sift-surface-2);
	}
</style>
