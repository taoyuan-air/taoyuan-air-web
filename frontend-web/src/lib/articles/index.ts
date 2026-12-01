import { httpArticlesApi } from './httpArticlesApi';
import type { ArticlesApi } from './articlesApi';

export const articlesApi: ArticlesApi = httpArticlesApi;
export * from './types';
export * from './articlesApi';
export * from './errorMessages';
