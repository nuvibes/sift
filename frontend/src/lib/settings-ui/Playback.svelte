<script lang="ts">
	import { onMount } from 'svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { Destinations } from '$lib/library/destinations.svelte';
	import { session } from '$lib/shell/session.svelte';
	import {
		popoutLeavesToMini,
		recallInterfaceState,
		rememberPopoutLeavesToMini
	} from '$lib/shell/interface-state.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import PaneLede from './PaneLede.svelte';
	import LayoutGlyph from '$lib/components/theater/LayoutGlyph.svelte';
	import { layout } from '$lib/theater/layouts';
	import SettingsList, { type SettingBlock } from './SettingsList.svelte';
	import { SettingsPanel } from './panel.svelte';
	import { COPY } from './Playback.search';
	import { bridge } from '$lib/bridge';
	import { screenOffer } from '$lib/remote/offer.svelte';
	import { explainAbsentRows, hiddenBy } from '$lib/settings-ui/settings-anchor.svelte';
	import { GREYED } from '$lib/tips/greyed';

	const panel = new SettingsPanel();

	const BLOCKS: SettingBlock[] = [
		{
			heading: COPY.leftOff,
			keys: [
				'playback.resume_enabled',
				'playback.resume_minimum_seconds',
				'playback.dwell_pictures'
			],
			dependsOn: { 'playback.resume_minimum_seconds': 'playback.resume_enabled' }
		},
		{ heading: COPY.converted, keys: ['playback.max_transcode_height', 'playback.cache_max_gb'] }
	];

	const SCREENSHOTS: SettingBlock[] = [
		{ heading: COPY.screenshots, keys: ['playback.screenshot'] }
	];
	const SCREENSHOT_FOLDER = 'playback.screenshot_folder';
	const SCREENSHOT = 'playback.screenshot';
	const destinations = new Destinations();
	destinations.follow();

	const ON_THE_PLAYER = ['playback.volume', 'playback.muted', 'playback.loop_mode'];

	$effect(() =>
		explainAbsentRows((key) => {
			if (panel.loading || panel.failed) return null;
			if (ON_THE_PLAYER.includes(key)) {
				const label = panel.entry(key)?.label;
				return label ? { because: COPY.onThePlayer(label) } : null;
			}
			if (key !== SCREENSHOT_FOLDER) return null;
			if (!session.isAdmin) return { because: COPY.folderIsAdmins, near: SCREENSHOT };
			const choice = panel.value(SCREENSHOT);
			if (choice === 'save') return null;
			const because = hiddenBy(panel.entry(key), panel.entry(SCREENSHOT), choice);
			return because ? { because, near: SCREENSHOT } : null;
		})
	);

	const THEATER: SettingBlock[] = [
		{
			heading: COPY.theater,
			keys: ['theater.layout', 'theater.autoplay', 'theater.timer_seconds', 'theater.resume'],
			pictures: { 'theater.layout': layoutPicture },
			tooltips: { 'theater.layout': (value) => layout(value).tooltip }
		}
	];

	let toMini = $state(true);

	const inTheApp = bridge.isDesktop();

	onMount(() => {
		void panel.load();
		if (session.isAdmin) void destinations.load();
		void recallInterfaceState().then(() => (toMini = popoutLeavesToMini()));
	});
</script>

{#snippet layoutPicture(option: { value: string; label: string })}
	<LayoutGlyph shape={layout(option.value)} />
{/snippet}

<PaneLede text={COPY.lede} />

{#if panel.loading}
	<Loading><RowSkeleton look="setting" rows={12} /></Loading>
{:else if panel.failed}
	<Problem failure={panel.failure} message={COPY.cannotLoad} />
{:else}
	<SettingsList {panel} blocks={BLOCKS} />

	<SettingsList {panel} blocks={SCREENSHOTS} />
	{@const folderRow = panel.entry(SCREENSHOT_FOLDER)}
	{#if panel.value(SCREENSHOT) === 'save' && session.isAdmin && folderRow}
		<SettingGroup>
			<LabelledRow
				id={SCREENSHOT_FOLDER}
				label={folderRow.label}
				help={folderRow.help}
				helpId="playback-screenshot-folder-help"
			>
				<Select
					label={folderRow.label}
					describedBy="playback-screenshot-folder-help"
					value={String(panel.value(SCREENSHOT_FOLDER) ?? '')}
					options={destinations.options}
					onValueChange={(next: string) => void panel.save(SCREENSHOT_FOLDER, next)}
				/>
			</LabelledRow>
		</SettingGroup>
	{/if}

	<SettingGroup heading={COPY.popout}>
		<LabelledRow
			id="playback.popout.leave_to_mini"
			label={COPY.leaveToMini.name}
			help={COPY.leaveToMini.help}
			helpId="playback-leave-to-mini-help"
			disclosure={COPY.leaveToMini.more}
		>
			<Switch
				label={COPY.leaveToMini.name}
				describedBy="playback-leave-to-mini-help"
				checked={toMini}
				onCheckedChange={(on) => {
					rememberPopoutLeavesToMini(on);
					toMini = on;
				}}
			/>
		</LabelledRow>
	</SettingGroup>

	<SettingGroup heading={COPY.remote}>
		<LabelledRow
			id="playback.remote.this_browser"
			label={COPY.thisBrowser.name}
			help={inTheApp ? COPY.thisBrowser.helpApp : COPY.thisBrowser.help}
			helpId="playback-remote-this-browser-help"
			disclosure={inTheApp ? COPY.thisBrowser.moreApp : COPY.thisBrowser.more}
		>
			<Hint
				onlyWhy
				heading={COPY.thisBrowser.name}
				sentence={inTheApp ? GREYED.alwaysInTheApp : ''}
			>
				<Switch
					label={COPY.thisBrowser.name}
					describedBy="playback-remote-this-browser-help"
					checked={inTheApp || screenOffer.thisBrowser}
					disabled={inTheApp}
					onCheckedChange={(on) => screenOffer.setThisBrowser(on)}
				/>
			</Hint>
		</LabelledRow>
	</SettingGroup>

	<SettingsList {panel} blocks={THEATER} />
{/if}
