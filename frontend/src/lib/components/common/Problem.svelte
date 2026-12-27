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
	import { session } from '$lib/shell/session.svelte';
	import SettingLink from './SettingLink.svelte';
	/*
	 * WHY NOT BITS-UI: bits-ui has no alert primitive. This is a coloured block with role="alert";
	 * a screen's failure, always announced, in the text red. A field's error is Field's.
	 */
	interface Props {
		/** What went wrong and what to do; nothing is drawn when absent. */
		message?: string | null;
		/** What was caught, where the screen has it. A fault in Sift itself is said here in place of
		 * `message`: trying again won't help, and its reference finds its line in the log. */
		failure?: unknown;
		/** Something to do about it, such as a link to the setting; drawn only with a message. */
		action?: Snippet;
		/** So a field can name this line in its `aria-describedby`, when the failure is about that field. */
		id?: string;
	}

	let { message, failure, action, id }: Props = $props();

	const fault = $derived(
		failure instanceof Error && 'reference' in failure && typeof failure.reference === 'string'
			? { said: failure.message, reference: failure.reference }
			: null
	);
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
