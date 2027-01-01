<script lang="ts">
	import { qrPicture } from '$lib/shell/qr';

	interface Props {
		text: string;
		label: string;
	}

	let { text, label }: Props = $props();
</script>

<img class="qr" src={qrPicture(text)} alt={label} />

<style>
	.qr {
		display: block;
		inline-size: var(--qr-square);
		block-size: var(--qr-square);
		image-rendering: pixelated;
		border-radius: var(--radius-sm);
	}
</style>
