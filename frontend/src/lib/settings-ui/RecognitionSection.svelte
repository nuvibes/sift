<script lang="ts" module>
	/** The words this block writes itself. Each row is named by its switch's own label. */
	export const COPY = {
		heading: 'Recognition',
		help: 'See whether face recognition, Smart Search and watermark reading are on, each linked to its own page.',
		on: 'On',
		off: 'Off',
		open: (pane: string) => `Open ${pane} settings`,
		models: 'Download the models in',
		device: 'Choose another device in',
		failed: "These switches couldn't be loaded. Reload the page to try again."
	} as const;
</script>

<script lang="ts">
	/* Where the three Recognition features stand: recognizing faces, describing files for Smart
	 * Search and reading watermarks, each with a link to its own pane, where its switch is. */
	import { onMount } from 'svelte';
	import { Problem, SettingLink } from '$lib/components/common';
	import { fetchSettings, type SettingEntry } from '$lib/settings-ui/settings';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import {
		FACES_DEVICE_KEY,
		FACES_ENABLED_KEY,
		faceSettings,
		type FaceSettings
	} from '$lib/people/faces.svelte';
	import {
		SEMANTIC_DEVICE_KEY,
		SEMANTIC_ENABLED_KEY,
		semanticStatus,
		type SemanticStatus
	} from '$lib/search/semantic.svelte';
	import {
		WATERMARKS_DEVICE_KEY,
		WATERMARKS_ENABLED_KEY,
		watermarkStatus,
		type WatermarkStatus
	} from '$lib/library/watermarks.svelte';
	import { askAgainWhile } from './ask-again.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import RecognitionNote from './RecognitionNote.svelte';
	import { runningOn } from './RecognitionPane.svelte';
	import { runsOn } from './runs-on.svelte';
	import { labelFor } from './sections';
	import { facesStatus } from './Faces.search';
	import { semanticStatusLine } from './Semantic.search';
	import { watermarksStatusLine } from './Watermarks.search';

	interface Props {
		/** The block's heading, where the page it stands on wants another. */
		heading?: string;
	}

	let { heading = COPY.heading }: Props = $props();

	/** What one switch says under itself. */
	interface Said {
		/** The switch's own setting. */
		key: string;
		/** Null while its route has not answered, so nothing is claimed before it has. */
		status: string | null;
		/** False where this device cannot run it at all: no row, only the sentence saying so. */
		offered: boolean;
		ready: boolean;
		caution: boolean;
		/** What is left to do on its own section: the models, or another device. */
		missing: 'models' | 'device' | null;
	}

	let entries = $state<Map<string, SettingEntry>>(new Map());
	let faces = $state<FaceSettings | null>(null);
	let semantic = $state<SemanticStatus | null>(null);
	let watermarks = $state<WatermarkStatus | null>(null);
	let loadFailed = $state(false);
	let failure: unknown = $state(null);

	const on = (key: string): boolean => Boolean(entries.get(key)?.value);

	const said = $derived.by((): Said[] => [facesSaid(), semanticSaid(), watermarksSaid()]);

	/** What the faces row says. */
	function facesSaid(): Said {
		const facesOn = on(FACES_ENABLED_KEY);
		const facesReady = facesOn && faces?.ready === true && !faces.device_problem;
		return {
			key: FACES_ENABLED_KEY,
			status: facesStatus(
				faces,
				facesOn,
				faces ? runningOn(entries.get(FACES_DEVICE_KEY), faces.device, runsOn.byFeature.faces) : ''
			),
			offered: true,
			ready: facesReady && !faces?.device_checking,
			caution: facesOn && faces !== null && !facesReady,
			missing:
				facesOn && faces?.device_problem
					? 'device'
					: facesOn && faces !== null && !faces.ready
						? 'models'
						: null
		};
	}

	/** What the Search by meaning row says. */
	function semanticSaid(): Said {
		const semanticOn = on(SEMANTIC_ENABLED_KEY);
		const semanticReady = semanticOn && semantic?.ready === true;
		return {
			key: SEMANTIC_ENABLED_KEY,
			status: semanticStatusLine(
				semantic,
				semanticOn,
				semantic
					? runningOn(entries.get(SEMANTIC_DEVICE_KEY), semantic.device, runsOn.byFeature.semantic)
					: ''
			),
			offered: semantic?.supported !== false,
			ready: semanticReady && !semantic?.device_checking,
			caution: semantic?.supported === false || (semanticOn && semantic !== null && !semanticReady),
			missing: semanticOn && semantic?.supported && !semantic.ready ? 'models' : null
		};
	}

	/** What the watermarks row says. */
	function watermarksSaid(): Said {
		const watermarksOn = on(WATERMARKS_ENABLED_KEY);
		const watermarksReady = watermarksOn && watermarks?.ready === true;
		return {
			key: WATERMARKS_ENABLED_KEY,
			status: watermarksStatusLine(
				watermarks,
				watermarksOn,
				watermarks
					? runningOn(
							entries.get(WATERMARKS_DEVICE_KEY),
							watermarks.device,
							runsOn.byFeature.watermarks
						)
					: ''
			),
			offered: true,
			ready: watermarksReady,
			caution: watermarksOn && watermarks !== null && !watermarksReady,
			missing: watermarksOn && watermarks !== null && !watermarks.ready ? 'models' : null
		};
	}

	onMount(() => {
		void load();
	});

	/* And again when a switch moves on its feature's pane, in a second window or by another admin. */
	whenChanged(settingChanges, () => void load());

	const checking = $derived(
		(on(FACES_ENABLED_KEY) && faces?.device_checking === true) ||
			(on(SEMANTIC_ENABLED_KEY) && semantic?.device_checking === true)
	);
	runsOn.readOnceKnown(() => checking);

	/* And while the server is still working out what a line here says. */
	askAgainWhile(
		() =>
			checking ||
			(on(FACES_ENABLED_KEY) && faces?.counted === false) ||
			(on(SEMANTIC_ENABLED_KEY) && semantic?.counted === false),
		async () => {
			const [face, meaning] = await Promise.all([
				faceSettings().catch(() => null),
				semanticStatus().catch(() => null)
			]);
			faces = face ?? faces;
			semantic = meaning ?? semantic;
		}
	);

	async function load() {
		try {
			const sections = await fetchSettings();
			const all = sections.flatMap((section) => section.settings ?? []);
			// Each feature's own answer, read side by side.
			const [face, meaning, marks] = await Promise.all([
				faceSettings().catch(() => null),
				semanticStatus().catch(() => null),
				watermarkStatus().catch(() => null)
			]);
			entries = new Map(all.map((entry) => [entry.key, entry]));
			faces = face;
			semantic = meaning;
			watermarks = marks;
			loadFailed = false;
		} catch (error) {
			[loadFailed, failure] = [true, error];
		}
	}
</script>

<!-- The way to each switch, one literal link per feature, for the gate that follows every link. -->
{#snippet openPane(key: string)}
	{#if key === FACES_ENABLED_KEY}
		<SettingLink section="faces" setting={key}>{COPY.open(labelFor('faces'))}</SettingLink>
	{:else if key === SEMANTIC_ENABLED_KEY}
		<SettingLink section="semantic" setting={key}>{COPY.open(labelFor('semantic'))}</SettingLink>
	{:else}
		<SettingLink section="watermarks" setting={key}>
			{COPY.open(labelFor('watermarks'))}
		</SettingLink>
	{/if}
{/snippet}

<!-- The way to what is left to do, one literal link per feature, so the gate that follows every
     settings link to its row can read each of them. -->
{#snippet whereTo(one: Said)}
	{#if one.missing === 'device'}
		{COPY.device}
		<SettingLink section="faces" setting="faces.device">{labelFor('faces')}</SettingLink>.
	{:else if one.key === FACES_ENABLED_KEY}
		{COPY.models}
		<SettingLink section="faces" setting="faces.download">{labelFor('faces')}</SettingLink>.
	{:else if one.key === SEMANTIC_ENABLED_KEY}
		{COPY.models}
		<SettingLink section="semantic" setting="semantic.download">
			{labelFor('semantic')}
		</SettingLink>.
	{:else}
		{COPY.models}
		<SettingLink section="watermarks" setting="watermarks.download">
			{labelFor('watermarks')}
		</SettingLink>.
	{/if}
{/snippet}

{#if loadFailed}
	<Problem {failure} message={COPY.failed} />
{:else}
	<SettingGroup id="importing.recognition" {heading} help={COPY.help}>
		{#each said as one (one.key)}
			{@const entry = entries.get(one.key)}
			{#if entry && one.offered}
				<LabelledRow label={entry.label ?? entry.key} looseColumn>
					{@render openPane(one.key)}
					<span class="state">{on(one.key) ? COPY.on : COPY.off}</span>
				</LabelledRow>
			{/if}
			{#if one.status !== null}
				<RecognitionNote status={one.status} ready={one.ready} caution={one.caution}>
					{#if one.missing}
						<p>{@render whereTo(one)}</p>
					{/if}
				</RecognitionNote>
			{/if}
		{/each}
	</SettingGroup>
{/if}

<style>
	.state {
		color: var(--sift-ink-2);
		font: var(--text-body);
	}
</style>
