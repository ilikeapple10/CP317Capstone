import { inject } from '@angular/core';
import { Router } from '@angular/router';
import { catchError, map, of } from 'rxjs';
import { ApiService } from './api.service';

export const sellerGuard = () => {
  const api = inject(ApiService);
  const router = inject(Router);
  // Signed-in shoppers get through so the seller page can tell them they need a seller account.
  return api.me().pipe(
    map((res) => (res.user ? true : router.createUrlTree(['/login']))),
    catchError(() => of(router.createUrlTree(['/login']))),
  );
};
