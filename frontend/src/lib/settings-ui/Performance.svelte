<script lang="ts">
	/* Performance: this device, and how Sift is doing on it. */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { fetchSettings, saveSettings } from '$lib/settings-ui/settings';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import GraphicsCard from './GraphicsCard.svelte';
	import ModelsOffer from '$lib/library/ModelsOffer.svelte';
	import GraphicsCardRemove from './GraphicsCardRemove.svelte';
	import PerformanceWait from './PerformanceWait.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import SuggestModels from './SuggestModels.svelte';
	import { GraphicsCardState } from './graphics-card-state.svelte';
	import { paneHeld } from './read-only';
	import { fetchHealth, type ServerHealth } from '$lib/shell/health';
	import { api } from '$lib/api/client';
	import { bridge, type LocalMachine } from '$lib/bridge';
	import type { components } from '$lib/api/schema';
	import {
		fetchSelfTest,
		startSelfTest,
		POLL_MS,
		type Recommendation,
		type SelfTest
	} from '$lib/shell/selftest';
	import { FACES_DEVICE_KEY } from '$lib/people/faces.svelte';
	import { SEMANTIC_DEVICE_KEY } from '$lib/search/semantic.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import Fold from '$lib/components/common/Fold.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { copyText } from '$lib/shell/clipboard';
	import { dayOf } from '$lib/shell/when';
	import { COPY, MEASURE_ANCHOR } from './Performance.search';
	import Concurrency from './Concurrency.svelte';
	import KeepingUp from './KeepingUp.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import SmbSigning from './SmbSigning.svelte';
	import PerformanceDrives from './PerformanceDrives.svelte';
	import PerformanceMeasured from './PerformanceMeasured.svelte';
	import Readings, { type Reading } from './Readings.svelte';
	import { momentary } from '$lib/tips/greyed';

	/* The graphics card, read once for the block that describes it and the row that deletes it. */
	const gpu = new GraphicsCardState();
	gpu.follow();
	/* Read only on a phone (`read-only.ts`): the rows hold themselves; the one press outside a
	   row asks the same pane. */
	const held = paneHeld();

	/* How long the tick stays before the button goes back to offering the copy. */
	const COPIED_FOR = 2000;

	/* The value of every setting there is, by key, for the two the readout needs: what face
	   recognition and Smart Search run on. */
	let elsewhere = $state(new Map<string, unknown>());
	let health = $state<ServerHealth | null>(null);

	/* What this device turned out to be, from the check the server runs once at startup. */
	type Hardware = components['schemas']['HardwareView'];
	let hardware = $state<Hardware | null>(null);

	/* THE OTHER COMPUTER, when there is one. */
	let here = $state<LocalMachine | null>(null);

	/* WHOSE MACHINE THE FIRST BLOCK IS ABOUT. "This machine" is only ever true of the desktop
	 * application running the library itself. */
	const serverBlockName = $derived(
		here === null && bridge.isDesktop() ? COPY.hardware.thisDevice : COPY.hardware.sifts
	);

	/** Bytes as something a person reads. Whole gigabytes: nobody tunes a machine to a decimal. */
	let machineEl = $state<HTMLElement | null>(null);
	let copied = $state(false);

	/* The table as words, read off the table itself so the copy cannot drift from it. */
	async function copyMachine(): Promise<void> {
		const lines = [...(machineEl?.querySelectorAll('.readings > div') ?? [])].map((row) => {
			const name = row.querySelector('dt')?.textContent?.trim() ?? '';
			const value = (row.querySelector('dd')?.textContent ?? '').replace(/\s+/g, ' ').trim();
			return `${name}: ${value}`;
		});
		copied = await copyText(lines.join('\n'));
		if (copied) setTimeout(() => (copied = false), COPIED_FOR);
	}

	function readableMemory(bytes: number | null): string {
		if (!bytes) return COPY.hardware.unknown;
		return `${Math.round(bytes / 1024 / 1024 / 1024)} GB`;
	}

	/* The installed memory, as a Windows dialog names it, not the smaller addressable figure
	   every sizing uses. */
	const memory = $derived(
		readableMemory(hardware?.installed_ram_bytes ?? hardware?.total_ram_bytes ?? null)
	);

	onMount(load);

	/* And again when a setting moves somewhere else: this account in a browser, a second window,
	 * or another admin changing one the installation shares. */
	whenChanged(settingChanges, () => void load());
	onMount(async () => {
		here = await bridge.localHardware();
		health = await fetchHealth();
		try {
			hardware = await api.get<Hardware>('/performance/hardware');
		} catch {
			// A machine that will not describe itself is not a reason to break the rest of the pane.
			hardware = null;
		}
	});

	async function load() {
		try {
			const sections = await fetchSettings();
			/* Every section: the device settings the readout reads belong to Smart Search and Faces. */
			elsewhere = new Map(
				sections.flatMap((one) => one.settings).map((entry) => [entry.key, entry.value])
			);
		} catch {
			// Left as it was: a row the readout cannot vouch for is not drawn (see `deviceWord`).
		}
	}

	let selfTest = $state<SelfTest | null>(null);
	/* What Sift's own run set, each key with the value it left; read again on the settings bell. */
	type FirstBenchmark = components['schemas']['FirstBenchmarkView'];
	let setBySift = $state(new Map<string, number>());
	async function readFirstRun(): Promise<void> {
		try {
			const run = await api.get<FirstBenchmark>('/performance/benchmark');
			setBySift = new Map(run.changes.map((one) => [one.key, one.after]));
		} catch {
			setBySift = new Map();
		}
	}
	/* Only a row Sift set and nobody has moved since stands under the sentence that says so. */
	function wasSet(one: Recommendation): boolean {
		return !one.changes_anything && setBySift.get(one.key) === one.current;
	}
	onMount(readFirstRun);
	whenChanged(settingChanges, () => void readFirstRun());
	/* How many files Sift reads at the same time from a share, as the server resolves it (0 is
	   automatic). */
	const shareReads = $derived(
		selfTest?.measurement?.storages?.some((one) => one.remote) ? (selfTest.share_reads_now ?? 0) : 0
	);
	let testing = $state(false);
	let testProblem = $state<string | undefined>(undefined);
	let canceling = $state(false);
	/* After a Cancel, whether a result was on file to carry on from; null when none was pressed. */
	let canceled = $state<boolean | null>(null);
	let applying = $state(false);

	const going = $derived(testing || (selfTest?.running ?? false));
	/* The encoding rounds are the run's first stage, and their bar and count end with it. */
	const encoding = $derived((selfTest?.step ?? 'encoding') === 'encoding');
	/* The run going's rungs (`progress`, never the result), and whether another can start. */
	const laddered = $derived(selfTest?.progress?.levels.length ?? 0);
	const rounds = $derived(selfTest?.rounds ?? 0);
	const climbing = $derived.by(() => {
		const levels = selfTest?.progress?.levels ?? [];
		if (laddered >= rounds || !encoding) return false;
		if (selfTest?.progress?.decode) return false;
		return levels.every((one) => one.responsive);
	});

	onMount(async () => {
		/* A run may still be going from before this screen was opened (the test lives on the
		   server, not in this tab), so the first thing to do is ask, not offer. */
		try {
			selfTest = await fetchSelfTest();
			if (selfTest.running) void watch();
		} catch {
			selfTest = null; // not an admin, or the server did not answer. The panel simply stays away.
		}
	});

	async function measure() {
		testProblem = undefined;
		canceled = null;
		testing = true;
		try {
			selfTest = await startSelfTest();
			await watch();
		} catch (error) {
			testProblem = error instanceof Error ? error.message : COPY.measure.cannotStart;
			testing = false;
		}
	}

	/* Activity's own cancel of the run's job, once, then the run read back. */
	async function cancel(): Promise<void> {
		const job = selfTest?.job_id;
		if (!job || canceling) return;
		canceling = true;
		testProblem = undefined;
		try {
			await api.post(`/jobs/${job}/cancel`);
			canceled = selfTest?.measured ?? false;
			await refresh();
		} catch (error) {
			testProblem = faultOr(error, COPY.measure.cannotCancel);
		} finally {
			canceling = false;
		}
	}

	/* After a Cancel: read the run back, which keeps the last result. */
	async function refresh(): Promise<void> {
		try {
			selfTest = await fetchSelfTest();
		} catch {
			// The watch below asks again.
		}
	}

	/* Poll until the server says it has finished; the run is the server's, so a page left finds it. */
	async function watch() {
		testing = true;
		try {
			for (;;) {
				await new Promise((wake) => setTimeout(wake, POLL_MS));
				selfTest = await fetchSelfTest();
				if (!selfTest.running) return;
			}
		} catch (error) {
			testProblem = error instanceof Error ? error.message : COPY.measure.stopped;
		} finally {
			testing = false;
		}
	}

	/* A suggestion that changes something, and one that only says the setting already matches. */
	const changing = (all: Recommendation[]) => all.filter((one) => one.changes_anything);
	const matching = (all: Recommendation[]) => all.filter((one) => !one.changes_anything);

	/* Through the ordinary settings save: the same validation and rollback as a typed number. */
	async function applyAll(recommendations: Recommendation[]) {
		const changes = changing(recommendations);
		if (changes.length === 0) return;
		applying = true;
		try {
			await saveSettings(Object.fromEntries(changes.map((one) => [one.key, one.suggested])));
			await load();
			/* Read back: the server compares against the CURRENT setting, so the apply button goes. */
			selfTest = await fetchSelfTest();
		} catch (error) {
			testProblem = error instanceof Error ? error.message : COPY.measure.cannotSave;
		} finally {
			applying = false;
		}
	}

	/** What each feature is running on right now, in the words the settings use. */
	const runningOn = $derived(
		(
			[
				{ what: COPY.hardware.faces, where: deviceWord(elsewhere.get(FACES_DEVICE_KEY)) },
				{ what: COPY.hardware.smartSearch, where: deviceWord(elsewhere.get(SEMANTIC_DEVICE_KEY)) },
				{
					what: COPY.hardware.converting,
					where: hardware?.transcode_encoders.length ? 'GPU' : 'CPU'
				}
			] as { what: string; where: string | null }[]
		).filter((one): one is { what: string; where: string } => one.where !== null)
	);

	/* The device as a word, or null where nothing says: a missing key is never read as the CPU.
	   Automatic is said as such: what it settles on is on each feature's own pane. */
	function deviceWord(value: unknown): string | null {
		if (value === 'nvidia' || value === 'amd') return 'GPU';
		if (value === 'cpu') return 'CPU';
		if (value === 'auto') return 'Automatic';
		return null;
	}

	type Card = Pick<components['schemas']['GpuCard'], 'name' | 'vram_bytes'> & {
		can_compute?: boolean;
	};

	/* A row per card: a machine can have more than one, and naming one is quietly wrong. */
	function cardRows(cards: Card[], mark: boolean): Reading[] {
		// Where several cards can do the work, Sift uses the first.
		const used = mark && cards.length > 1 ? cards.findIndex((card) => card.can_compute) : -1;
		return cards.map((card, at) => ({
			name: at === 0 ? COPY.hardware.gpu : COPY.hardware.alsoInstalled,
			value: `${card.name ?? COPY.hardware.unnamedGpu}${
				card.vram_bytes ? `, ${readableMemory(card.vram_bytes)}` : ''
			}${at === used ? COPY.hardware.usesThisOne : ''}`
		}));
	}

	/* CPU, memory and GPU in view, the rest under More about this; Copy reads both. */
	const serverRows = $derived.by((): { shown: Reading[]; folded: Reading[] } => {
		if (!hardware) return { shown: [], folded: [] };
		const unnamed = hardware.cuda || hardware.rocm;
		const cards = hardware.gpu_cards?.length
			? cardRows(hardware.gpu_cards, true)
			: [
					{
						name: COPY.hardware.gpu,
						value: unnamed ? COPY.hardware.unnamedPresent : COPY.hardware.noGpu
					}
				];
		const encoders = hardware.transcode_encoders;
		return {
			shown: [
				{ name: COPY.hardware.cpu, value: hardware.cpu_model ?? COPY.hardware.unknown },
				{ name: COPY.hardware.memory, value: memory },
				cards[0]
			],
			folded: [
				{ name: COPY.hardware.threads, value: String(hardware.cpu_count) },
				...runningOn.map((one) => ({ name: one.what, value: one.where })),
				...cards.slice(1),
				...(hardware.gpu_driver
					? [{ name: COPY.hardware.driver, value: hardware.gpu_driver }]
					: []),
				{
					name: COPY.hardware.encoders,
					value: encoders.length > 0 ? encoders.join(', ') : COPY.hardware.noEncoders
				}
			]
		};
	});

	const hereRows = $derived(
		here
			? [
					{ name: COPY.hardware.cpu, value: here.cpu_model ?? COPY.hardware.unknown },
					{ name: COPY.hardware.threads, value: String(here.thread_count) },
					{ name: COPY.hardware.memory, value: readableMemory(here.installed_ram_bytes) },
					...cardRows(here.gpu_cards, false)
				]
			: []
	);
</script>

<section class="performance">
	<p class="lede">{COPY.lede}</p>

	<!-- First, the question this pane is opened with. It is read again as settings change, so it
	     also answers "did that help" after a change below. -->
	{#if health}
		<KeepingUp {health} {selfTest} />
	{/if}

	<!-- What a person changes here: how much Sift does at the same time, and how much less while
	     somebody works. -->
	<Concurrency />

	<!-- The benchmark; its advice goes through the settings save. -->
	{#if selfTest}
		<div class="block" data-testid="self-test">
			<SectionHeading id={MEASURE_ANCHOR}>{COPY.measure.name}</SectionHeading>
			<div class="self-test">
				<!-- Before a run: what helps it, and before the first, what waits on it. `measured`,
				     not `finished`, as rates outlive a restart. -->
				{#snippet before()}
					{#if !selfTest?.measured}
						<span data-testid="self-test-unmeasured">{COPY.measure.unmeasured}</span>
					{/if}
					<span data-testid="self-test-quiet">{COPY.measure.quiet}</span>
				{/snippet}
				<!-- A suggestion as a row: the change at the end, the server's reason folded. Only one
				     that changes something; the rest are listed under the fold. -->
				{#snippet suggestions(rows: Recommendation[], testid: string)}
					{#if rows.length > 0}
						<div data-testid={testid}>
							{#each rows as one (one.key)}
								<div class="suggestion" data-key={one.key}>
									<LabelledRow
										label={one.label}
										help={one.reason.startsWith('Measured') ? COPY.measure.measuredHere : undefined}
										disclosure={one.reason}
										looseColumn
									>
										<!-- The arrow character, not "-&gt;": what is on screen is typeset. -->
										<span class="numbers">
											{one.current === 0 ? COPY.measure.automatic : one.current} &rarr;
											<strong>
												{one.suggested === 0 ? COPY.measure.automatic : one.suggested}
											</strong>
										</span>
									</LabelledRow>
								</div>
							{/each}
						</div>
					{/if}
				{/snippet}
				<LabelledRow
					id="performance.benchmark"
					label={COPY.measure.row}
					help={COPY.measure.help}
					disclosure={COPY.measure.about(selfTest.whole_seconds, selfTest.whole_timed)}
					foot={going ? undefined : before}
					wide
				>
					<!-- A pane held read only draws no press, as its other rows draw none. -->
					{#if !held()}
						<span class="presses">
							<Button
								tone="secondary"
								icon="play_arrow"
								onclick={measure}
								busy={going}
								disabled={momentary(applying || going)}
							>
								{selfTest.finished || selfTest.measured ? COPY.measure.again : COPY.measure.run}
							</Button>
							{#if going && selfTest.job_id}
								<Button
									tone="secondary"
									busy={canceling}
									disabled={canceling}
									onclick={() => void cancel()}
								>
									{COPY.measure.cancel}
								</Button>
							{/if}
						</span>
					{/if}
				</LabelledRow>

				<Problem message={testProblem} />
				{#if canceled !== null && !going}
					<p class="verdict" data-testid="self-test-canceled">{COPY.measure.canceled(canceled)}</p>
				{/if}

				{#if going}
					<!-- The encoding stage's bar is its rounds; every later stage's is the time left. -->
					<div data-testid="self-test-running">
						<Empty scope="block" busy>{COPY.measure.busy}</Empty>
					</div>
					<div class="rounds">
						{#if encoding && rounds > 0}
							<ProgressBar value={laddered} max={rounds} label={COPY.measure.name} />
							<p class="verdict" data-testid="self-test-rounds">
								{climbing
									? COPY.measure.round(laddered + 1, rounds)
									: COPY.measure.roundsDone(laddered, rounds, selfTest.step === 'encoding')}
							</p>
						{:else if selfTest.step && COPY.measure.stage(selfTest.step)}
							<p class="verdict" data-testid="self-test-step">
								{COPY.measure.stage(selfTest.step)}
							</p>
						{/if}
						<PerformanceWait
							bar={!encoding}
							left={selfTest.seconds_left}
							read={selfTest}
							jobId={null}
							stop="cancel"
						/>
					</div>
				{/if}

				{#if !going && selfTest.stands_from}
					<p class="verdict" data-testid="self-test-stands">
						{COPY.measure.stands(dayOf(selfTest.stands_from))}
					</p>
				{/if}

				<!-- The last run's verdict, never under a run going: that run may change it. -->
				{#if !going && selfTest.measurement?.failed}
					<!-- A test that could not run is not a machine that is slow, and the two call for opposite
					     things. Said plainly rather than shown as a result of zero. -->
					<p class="verdict" data-testid="self-test-failed">
						{COPY.measure.failed(selfTest.measurement.failed)}
					</p>
				{:else if !going && selfTest.finished && selfTest.recommendations.length > 0}
					{@const changes = changing(selfTest.recommendations)}
					{@const set = matching(selfTest.recommendations).filter(wasSet)}
					{@const same = matching(selfTest.recommendations)}
					{#if set.length > 0}
						<p class="verdict" data-testid="self-test-set-by-sift">
							{COPY.measure.setBySift(set.length)}
						</p>
						{#if changes.length > 0}
							<p class="verdict apart" data-testid="self-test-not-set">
								{COPY.measure.notSet(changes.length)}
							</p>
						{/if}
					{/if}
					{@render suggestions(changes, 'self-test-suggested')}
					<!-- Not on a pane held read only: applying is a change to how hard the computer works. -->
					{#if changes.length > 0 && !held()}
						<LabelledRow help={COPY.measure.nothingYet}>
							<Button
								onclick={() => applyAll(selfTest?.recommendations ?? [])}
								disabled={momentary(applying)}
							>
								{applying ? COPY.measure.applying : COPY.measure.apply(changes.length)}
							</Button>
						</LabelledRow>
					{:else if changes.length === 0}
						<p class="verdict" data-testid="self-test-agrees">
							{COPY.measure.agrees}
						</p>
					{/if}
					{#if changes.length > 0 && same.length > 0}
						<p class="verdict quiet-line" data-testid="self-test-matched">
							{COPY.measure.matched(same.length, same[0].label)}
						</p>
					{/if}
				{:else if !going && selfTest.finished}
					<p class="verdict">
						{COPY.measure.notEnough}
					</p>
				{/if}

				{#if selfTest.whole_to_come && !going}
					<p class="verdict" data-testid="self-test-whole">
						{COPY.measure.wholeToCome(selfTest.whole_due)}
					</p>
				{/if}

				{#if selfTest.finished && !going}
					<PerformanceMeasured {selfTest} same={matching(selfTest.recommendations)} />
				{/if}

				{#if selfTest.finished && (selfTest.measurement?.storages?.length ?? 0) > 0}
					<PerformanceDrives storages={selfTest.measurement?.storages ?? []} {shareReads} />
				{/if}

				<!-- Beside what the benchmark says of the drives: the one setting of Windows' that limits
				     reading from a network share. -->
				<SmbSigning />
			</div>
		</div>
	{/if}

	<!-- What the machine is: read for a bug report more than to decide anything. -->
	{#if hardware}
		<div class="machine" data-testid="hardware" bind:this={machineEl}>
			<!-- WHOSE MACHINE. -->
			<SectionHeading>
				{serverBlockName}
				{#snippet actions()}
					<!-- Somebody asking for help with Sift is asked what their machine is, and reading a
					     table back by hand is how a wrong answer gets given. -->
					<Tooltip label={copied ? COPY.hardware.copied : COPY.hardware.copy}>
						<Button
							tone="ghost"
							icon={copied ? 'check' : 'content_copy'}
							aria-label={COPY.hardware.copyDetails}
							onclick={() => void copyMachine()}
						/>
					</Tooltip>
				{/snippet}
			</SectionHeading>
			<Readings rows={serverRows.shown} />
			<MoreAbout><Readings rows={serverRows.folded} /></MoreAbout>
			<!--
				What Sift noticed about this machine, not a failure of anything anybody did, so it is
				not a `Problem` and is deliberately not announced as one.
			-->
			{#each hardware.warnings as note, at (`${at}:${note}`)}
				<p class="note">{note}</p>
			{/each}
		</div>
	{/if}

	{#if here}
		<!-- THE COMPUTER THE PERSON IS ACTUALLY SITTING AT, and only when it is a different one. -->
		<div class="machine" data-testid="local-hardware">
			<SectionHeading>{COPY.hardware.thisDevice}</SectionHeading>
			<Readings rows={hereRows} />
			<p class="note">{COPY.hardware.elsewhere}</p>
		</div>
	{/if}

	<!-- Straight after the table that names the card: this says what to do when it isn't used. -->
	<GraphicsCard card={gpu} />

	<!-- Every model in one press: what Browse suggests on a new install, kept here for later. -->
	<ModelsOffer placed="settings" />
	<!-- A switch set once per install, so folded; a search for it opens the fold. -->
	<Fold summary={COPY.suggesting} id="performance.suggesting"><SuggestModels /></Fold>

	<!-- LAST, whatever else the pane holds: the one act here that takes something away sits where
	     nobody reaches it on the way to something else. -->
	<GraphicsCardRemove card={gpu} />
</section>

<style>
	/* The measurement's own column, under its heading. */
	.self-test {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	/* A suggestion's wrapper only carries its key: the row inside lays itself out. */
	.suggestion {
		display: contents;
	}

	.numbers {
		color: var(--sift-ink-2);
		font: var(--text-body);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}

	.numbers strong {
		color: var(--sift-ink);
		font-weight: 600;
	}

	/* No width of its own: the shell caps the content once, for every pane. */
	.performance > .lede {
		margin-block-end: var(--space-6);
	}

	/* The machine notes above. Quieter than a problem and not red: nothing is wrong. */
	.note {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.lede {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	/* A block of this page that is not a `SettingGroup` but reads as one: its heading, then what
	 * it holds. */
	.machine,
	.block {
		margin-block-end: var(--space-8);
	}

	/* Run and, while it goes, Cancel, side by side on the row. */
	.presses {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.verdict {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	.verdict.apart {
		margin-block-start: var(--space-4);
	}

	.verdict.quiet-line {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	/* The bar, the count under it and the wait's time and press, as one block held off the
	   sentence above. */
	.rounds {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-block-start: var(--space-3);
		max-inline-size: var(--reading-measure);
	}
</style>
