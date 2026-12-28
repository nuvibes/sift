<script lang="ts">
	/* Maintenance on a phone, where it is read only: what there is to delete, and how long
	   quarantined files are kept. */
	import { onMount } from 'svelte';
	import { Empty, Problem, Skeleton } from '$lib/components/common';
	import { jobChanges, whenChanged } from '$lib/library/changes.svelte';
	import { formatBytes } from './maintenance-state.svelte';
	import { COPY } from './Maintenance.search';
	import { SettingsPanel } from './panel.svelte';
	import Readings from './Readings.svelte';
	import { Tidy } from './tidy.svelte';

	const KEEP_DAYS_KEY = 'quarantine.keep_days';
	const tidy = new Tidy();
	const panel = new SettingsPanel();

	onMount(() => {
		void tidy.load();
		void panel.load();
	});
	whenChanged(jobChanges, () => void tidy.load());

	const holding = $derived(
		tidy.worthDoing.flatMap((one) => {
			if (!one.count) return [];
			const said = COPY.howMany(one.count, one.noun, one.nouns);
			const value = one.frees_bytes ? COPY.toFree(said, formatBytes(one.frees_bytes)) : said;
			return [{ name: one.title, value }];
		})
	);
	const kept = $derived(
		panel.pick(KEEP_DAYS_KEY).map((entry) => {
			const days = panel.value(entry.key) ?? entry.default;
			const never = days === 0 ? entry.automatic_label : undefined;
			return { name: entry.label ?? entry.key, value: never ?? `${days} ${entry.unit ?? ''}` };
		})
	);
</script>

{#if tidy.loaded}
	{#if holding.length === 0}<Empty scope="block">{COPY.nothing}</Empty>{/if}
	<Readings rows={[...holding, ...kept]} />
{:else if tidy.loading}
	<Skeleton lines={3} />
{:else}
	<Problem failure={tidy.failure} message={COPY.cannotCheck} />
{/if}
