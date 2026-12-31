import { HttpInterceptorFn } from '@angular/common/http';

export const authInterceptor: HttpInterceptorFn = (request, next) => {
  if (typeof window === 'undefined') return next(request);
  const key = window.localStorage.getItem('avco.apiKey')?.trim();
  if (!key) return next(request);
  return next(request.clone({
    setHeaders: {
      Authorization: `Bearer ${key}`,
    },
  }));
};
