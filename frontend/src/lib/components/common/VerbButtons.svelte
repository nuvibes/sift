<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'VerbButtons',
		category: 'composition',
		role: 'a declared list of verbs drawn as buttons',
		basis: 'composes:Button,MenuButton,SplitButton',
		states: ['default', 'with a group', 'with another way']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is nothing left here for it to do. */
	import Icon from '$lib/components/Icon.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import RatingChip from '$lib/components/common/RatingChip.svelte';
	import SplitButton from '$lib/components/common/SplitButton.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import type { Verb } from '$lib/components/common/verbs';
	import { glyphsAlone } from '$lib/components/common/bar-room';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';

	interface Props {
		verbs: readonly Verb[];
		ids: string[];
	}

	let { verbs, ids }: Props = $props();

	/* DRESSED BY: .label (ActionBar takes a press's word out of sight where its room runs out, and */
	const alone = glyphsAlone();
</script>

{#snippet press(verb: Verb)}
	<button
		type="button"
		class={verb.destructive ? 'destructive' : undefined}
		disabled={verb.disabled ?? false}
		onclick={() => verb.run?.(ids)}
	>
		<Icon name={verb.icon} size={18} filled={verb.filled ?? false} />
		<span class="label">{verb.label}</span>
	</button>
{/snippet}

{#each verbs as verb (verb.id)}
	{#if verb.children}
		{#if phoneWidth.yes}
			<MenuButton label={verb.label}>
				{#snippet trigger({ props })}
					<button {...props} type="button">
						<Icon name={verb.icon} size={18} filled={verb.filled ?? false} />
						{verb.label}
					</button>
				{/snippet}
				<VerbMenuItems verbs={verb.children} {ids} />
			</MenuButton>
		{:else}
			<MenuButton label={verb.label} words={verb.label}>
				<VerbMenuItems verbs={verb.children} {ids} />
			</MenuButton>
		{/if}
	{:else if verb.stars}
		<RatingChip
			rating={verb.rating ?? null}
			onchange={(value) => verb.rate?.(ids, value)}
			label={verb.label}
			words={phoneWidth.yes ? verb.label : undefined}
		/>
	{:else if verb.disabled && verb.why}
		<Tooltip label={alone?.() ? `${verb.label}: ${verb.why}` : verb.why} stretch={phoneWidth.yes}>
			<button type="button" class="unanswerable {verb.destructive ? 'destructive' : ''}" disabled>
				<Icon name={verb.icon} size={18} filled={verb.filled ?? false} />
				<span class="label">{verb.label}</span>
			</button>
		</Tooltip>
	{:else if verb.ways}
		<SplitButton
			icon={verb.icon}
			leadLabel={verb.label}
			trailingLabel={`More ways to ${verb.label.toLowerCase()}`}
			disabled={verb.disabled ?? false}
			onclick={() => verb.run?.(ids)}
		>
			{verb.label}
			{#snippet menu()}
				<VerbMenuItems verbs={verb.ways ?? []} {ids} />
			{/snippet}
		</SplitButton>
	{:else if phoneWidth.yes}
		{@render press(verb)}
	{:else}
		<Tooltip label={alone?.() ? verb.label : ''}>{@render press(verb)}</Tooltip>
	{/if}
{/each}

<style>
	.unanswerable {
		pointer-events: none;
	}
</style>
