/* The press that downloads every model, as `GET /performance/models` answers it. */

import type { components } from '$lib/api/schema';

export type ModelPieceView = components['schemas']['ModelPieceView'];
export type GpuPieceView = components['schemas']['GpuPieceView'];
export type ModelsOfferView = components['schemas']['ModelsOfferView'];
