<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import { onDestroy, onMount } from 'svelte';
	import { fetchSettings, saveSettings } from '$lib/settings-ui/settings';
	import {
		jobChanges,
		settingChanges,
		WalkingPace,
		whenChanged
	} from '$lib/library/changes.svelte';
	import GraphicsCard from './GraphicsCard.svelte';
	import ModelsOffer from '$lib/library/ModelsOffer.svelte';
	import GraphicsCardRemove from './GraphicsCardRemove.svelte';
	import PerformanceWait from './PerformanceWait.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import SuggestModels from './SuggestModels.svelte';
	import { GraphicsCardState } from './graphics-card-state.svelte';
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
	import { AUTOMATIC } from './ceiling';
	import Concurrency from './Concurrency.svelte';
	import KeepingUp from './KeepingUp.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import SmbSigning from './SmbSigning.svelte';
	import PerformanceDrives from './PerformanceDrives.svelte';
	import PerformanceMeasured from './PerformanceMeasured.svelte';
	import Readings, { type Reading } from './Readings.svelte';
	import { momentary } from '$lib/tips/greyed';

	const gpu = new GraphicsCardState();
	gpu.follow();

	const COPIED_FOR = 2000;

	let elsewhere = $state(new Map<string, unknown>());
	let health = $state<ServerHealth | null>(null);

	type Hardware = components['schemas']['HardwareView'];
	let hardware = $state<Hardware | null>(null);

	let here = $state<LocalMachine | null>(null);

	const serverBlockName = $derived(
		here === null && bridge.isDesktop() ? COPY.hardware.thisDevice : COPY.hardware.sifts
	);

	let machineEl = $state<HTMLElement | null>(null);
	let copied = $state(false);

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

	const memory = $derived(
		readableMemory(hardware?.installed_ram_bytes ?? hardware?.total_ram_bytes ?? null)
	);

	onMount(load);

	whenChanged(settingChanges, () => void load());
	onMount(async () => {
		here = await bridge.localHardware();
		health = await fetchHealth();
		try {
			hardware = await api.get<Hardware>('/performance/hardware');
		} catch {
			hardware = null;
		}
	});

	async function load() {
		try {
			const sections = await fetchSettings();
			elsewhere = new Map(
				sections.flatMap((one) => one.settings).map((entry) => [entry.key, entry.value])
			);
		} catch {}
	}

	let selfTest = $state<SelfTest | null>(null);
	const shareReads = $derived(
		selfTest?.measurement?.storages?.some((one) => one.remote) ? (selfTest.share_reads_now ?? 0) : 0
	);
	let testing = $state(false);
	let testProblem = $state<string | undefined>(undefined);
	let canceling = $state(false);
	let canceled = $state<boolean | null>(null);
	let applying = $state(false);

	const going = $derived(testing || (selfTest?.running ?? false));
	const encoding = $derived((selfTest?.step ?? 'encoding') === 'encoding');
	const laddered = $derived(selfTest?.progress?.levels.length ?? 0);
	const rounds = $derived(selfTest?.rounds ?? 0);
	const climbing = $derived.by(() => {
		const levels = selfTest?.progress?.levels ?? [];
		if (laddered >= rounds || !encoding) return false;
		if (selfTest?.progress?.decode) return false;
		return levels.every((one) => one.responsive);
	});

	onMount(async () => {
		try {
			selfTest = await fetchSelfTest();
			if (selfTest.running && !left) void watch();
		} catch {
			selfTest = null;
		}
	});

	whenChanged(
		jobChanges,
		new WalkingPace(async () => {
			if (testing || selfTest === null) return;
			const heard = await fetchSelfTest();
			if (testing) return;
			selfTest = heard;
			if (!heard.running) return;
			canceled = null;
			testProblem = undefined;
			void watch();
		})
	);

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

	async function refresh(): Promise<void> {
		try {
			selfTest = await fetchSelfTest();
		} catch {}
	}

	let left = false;
	onDestroy(() => (left = true));

	async function watch() {
		testing = true;
		try {
			for (;;) {
				await new Promise((wake) => setTimeout(wake, POLL_MS));
				if (left) return;
				selfTest = await fetchSelfTest();
				if (!selfTest.running) return;
			}
		} catch (error) {
			testProblem = error instanceof Error ? error.message : COPY.measure.stopped;
		} finally {
			testing = false;
		}
	}

	const measuredNumbers = $derived.by((): Recommendation[] => {
		const fixed =
			elsewhere.get('faces.machine_budget') === 'threads' &&
			elsewhere.get('faces.thread_count') !== AUTOMATIC;
		const all = selfTest?.recommendations ?? [];
		return fixed ? all.filter((one) => one.key !== 'faces.core_share') : all;
	});
	const yours = $derived(measuredNumbers.filter((one) => one.differs));
	const used = $derived(measuredNumbers.filter((one) => !one.differs && one.sure));
	const unsure = $derived(measuredNumbers.filter((one) => !one.differs && !one.sure));

	async function allAutomatic(): Promise<void> {
		applying = true;
		try {
			await saveSettings(Object.fromEntries(yours.map((one) => [one.key, AUTOMATIC])));
			await load();
			selfTest = await fetchSelfTest();
		} catch (error) {
			testProblem = error instanceof Error ? error.message : COPY.measure.cannotSave;
		} finally {
			applying = false;
		}
	}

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

	function deviceWord(value: unknown): string | null {
		if (value === 'nvidia' || value === 'amd') return 'GPU';
		if (value === 'cpu') return 'CPU';
		if (value === 'auto') return 'Automatic';
		return null;
	}

	type Card = Pick<components['schemas']['GpuCard'], 'name' | 'vram_bytes'> & {
		can_compute?: boolean;
	};

	function cardRows(cards: Card[], mark: boolean): Reading[] {
		const used = mark && cards.length > 1 ? cards.findIndex((card) => card.can_compute) : -1;
		return cards.map((card, at) => ({
			name: at === 0 ? COPY.hardware.gpu : COPY.hardware.alsoInstalled,
			value: `${card.name ?? COPY.hardware.unnamedGpu}${
				card.vram_bytes ? `, ${readableMemory(card.vram_bytes)}` : ''
			}${at === used ? COPY.hardware.usesThisOne : ''}`
		}));
	}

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

	{#if health}
		<KeepingUp {health} {selfTest} />
	{/if}

	<Concurrency />

	{#if selfTest}
		<div class="block" data-testid="self-test">
			<SectionHeading id={MEASURE_ANCHOR}>{COPY.measure.name}</SectionHeading>
			<div class="self-test">
				{#snippet before()}
					{#if !selfTest?.measured}
						<span data-testid="self-test-unmeasured">{COPY.measure.unmeasured}</span>
					{/if}
					<span data-testid="self-test-quiet">{COPY.measure.quiet}</span>
				{/snippet}
				{#snippet suggestions(rows: Recommendation[], testid: string)}
					{#if rows.length > 0}
						<div data-testid={testid}>
							{#each rows as one (one.key)}
								<div class="suggestion" data-key={one.key}>
									<LabelledRow
										label={one.label}
										help={COPY.measure.measuredHere}
										disclosure={one.reason}
										looseColumn
									>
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
				</LabelledRow>

				<Problem message={testProblem} />
				{#if canceled !== null && !going}
					<p class="verdict" data-testid="self-test-canceled">{COPY.measure.canceled(canceled)}</p>
				{/if}

				{#if going}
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
							most={!selfTest.whole_timed}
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

				{#if !going && selfTest.measurement?.failed}
					<p class="verdict" data-testid="self-test-failed">
						{COPY.measure.failed(selfTest.measurement.failed)}
					</p>
				{:else if !going && selfTest.finished && selfTest.recommendations.length > 0}
					{@render suggestions(yours, 'self-test-suggested')}
					{#if yours.length > 0}
						<LabelledRow help={COPY.measure.yours(yours.length)}>
							<Button onclick={allAutomatic} disabled={momentary(applying)}>
								{applying ? COPY.measure.applying : COPY.measure.apply(yours.length)}
							</Button>
						</LabelledRow>
					{:else if used.length > 0}
						<p class="verdict" data-testid="self-test-agrees">
							{COPY.measure.agrees}
						</p>
					{/if}
					{#if unsure.length > 0}
						<p class="verdict apart" data-testid="self-test-not-set">
							{COPY.measure.unsure(unsure.length)}
						</p>
						{@render suggestions(unsure, 'self-test-unsure')}
					{/if}
					{#if yours.length > 0 && used.length > 0}
						<p class="verdict quiet-line" data-testid="self-test-matched">
							{COPY.measure.matched(used.length)}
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
					<PerformanceMeasured {selfTest} same={used} />
				{/if}

				{#if selfTest.finished && (selfTest.measurement?.storages?.length ?? 0) > 0}
					<PerformanceDrives storages={selfTest.measurement?.storages ?? []} {shareReads} />
				{/if}

				<SmbSigning />
			</div>
		</div>
	{/if}

	{#if hardware}
		<div class="machine" data-testid="hardware" bind:this={machineEl}>
			<SectionHeading>
				{serverBlockName}
				{#snippet actions()}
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
			{#each hardware.warnings as note, at (`${at}:${note}`)}
				<p class="note">{note}</p>
			{/each}
		</div>
	{/if}

	{#if here}
		<div class="machine" data-testid="local-hardware">
			<SectionHeading>{COPY.hardware.thisDevice}</SectionHeading>
			<Readings rows={hereRows} />
			<p class="note">{COPY.hardware.elsewhere}</p>
		</div>
	{/if}

	<GraphicsCard card={gpu} />

	<ModelsOffer placed="settings" />
	<Fold summary={COPY.suggesting} id="performance.suggesting"><SuggestModels /></Fold>

	<GraphicsCardRemove card={gpu} />
</section>

<style>
	.self-test {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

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

	.performance > .lede {
		margin-block-end: var(--space-6);
	}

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

	.machine,
	.block {
		margin-block-end: var(--space-8);
	}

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

	.rounds {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-block-start: var(--space-3);
		max-inline-size: var(--reading-measure);
	}
</style>
