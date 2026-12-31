<script lang="ts">
	/* The columns of Tasks and Activity: every list on the tab is one of these, so a state stands at
	 * one x in all of them. In a narrow window the bar, the last run and the When fold into the
	 * opened row; on a phone each row is stacked (`GridRow`). */
	import type { Snippet } from 'svelte';
	import { COPY } from './JobsScreen.search';

	interface Props {
		/** Names the table for a screen reader. */
		label: string;
		/** Whether the headings are drawn; they are read out either way. */
		heads?: boolean;
		id?: string;
		children: Snippet;
	}

	let { label, heads = false, id, children }: Props = $props();

	const { columns } = COPY;
</script>

<div class="task-frame" {id}>
	<div class="task-grid" role="table" aria-label={label}>
		<div class="heads" class:unseen={!heads} role="row">
			<span role="columnheader" class="name">{columns.task}</span>
			<span role="columnheader">{columns.status}</span>
			<span role="columnheader" class="done">{columns.progress}</span>
			<span role="columnheader" class="left">{columns.left}</span>
			<span role="columnheader" class="wide">{columns.last}</span>
			<span role="columnheader" class="wide">{columns.when}</span>
			<span role="columnheader"><span class="unseen">{COPY.presses}</span></span>
		</div>
		{@render children()}
	</div>
</div>

<style>
	.task-frame {
		container: tasks / inline-size;
	}

	/* Fixed tracks but the name's, so lists of one width line up whatever they hold. */
	.task-grid {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 11.5rem 12rem 7.5rem 5.75rem 10.75rem 13rem;
		column-gap: var(--space-2);
	}

	.heads {
		display: grid;
		grid-column: 1 / -1;
		grid-template-columns: subgrid;
		align-items: center;
		min-block-size: var(--touch-target);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.name {
		padding-inline-start: var(--space-6);
	}

	.done {
		text-align: end;
	}

	.left {
		padding-inline-start: var(--space-2);
	}

	@container tasks (max-width: 74.99rem) {
		.task-grid {
			grid-template-columns: minmax(0, 1fr) 11.5rem 9.5rem 7rem 5.5rem;
		}

		.wide {
			display: none;
		}
	}

	@container tasks (max-width: 44.99rem) {
		.task-grid {
			grid-template-columns: minmax(0, 1fr) 9.25rem 6.5rem;
		}

		.done,
		.left {
			display: none;
		}
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.task-grid {
			display: block;
		}

		.heads {
			display: none;
		}
	}
</style>
