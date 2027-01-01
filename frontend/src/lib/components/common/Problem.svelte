<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Problem',
		category: 'composition',
		role: 'the line a screen shows when something failed, announced once',
		basis: 'own',
		states: [
			'default',
			'with a retry',
			'a fault in Sift, to an admin',
			'a fault in Sift, to a guest'
		]
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import { faultIn } from '$lib/api/fault';
	import { session } from '$lib/shell/session.svelte';
	import SettingLink from './SettingLink.svelte';
	/* WHY NOT BITS-UI: bits-ui has no alert primitive. */
	interface Props {
		message?: string | null;
		failure?: unknown;
		action?: Snippet;
		id?: string;
	}

	let { message, failure, action, id }: Props = $props();

	const fault = $derived(faultIn(failure) ?? faultIn(message));
</script>

{#if message}
	<p class="problem" role="alert" {id}>
		{fault?.said ?? message}{#if fault && session.isAdmin}{' '}<SettingLink
				section="logs"
				setting="activity.log.lines"
				find={fault.reference}
			>
				Open the log
			</SettingLink>{/if}{#if action}&nbsp;{@render action()}{/if}
	</p>
{/if}

<style>
	.problem {
		margin-block-end: var(--space-4);
		padding: var(--space-3) var(--space-4);
		border-radius: var(--radius-md);
		background: var(--sift-bad-bg);
		color: var(--sift-bad-text);
		font: var(--text-body-sm);
		overflow-wrap: anywhere;
	}
</style>
