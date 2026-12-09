import { Routes } from '@angular/router';

import { authGuard, guestGuard } from './core/auth.guard';
import { AdvisorComponent } from './pages/advisor/advisor.component';
import { FlyersComponent } from './pages/flyers/flyers.component';
import { LoginComponent } from './pages/login/login.component';
import { OnboardingComponent } from './pages/onboarding/onboarding.component';
import { ProfileComponent } from './pages/profile/profile.component';
import { ShoppingListComponent } from './pages/shopping-list/shopping-list.component';
import { UploadComponent } from './pages/upload/upload.component';

export const routes: Routes = [
  { path: 'login', component: LoginComponent, canActivate: [guestGuard] },
  { path: 'welcome', component: OnboardingComponent, canActivate: [authGuard] },
  { path: 'advisor', component: AdvisorComponent, canActivate: [authGuard] },
  { path: 'shopping-list', component: ShoppingListComponent, canActivate: [authGuard] },
  { path: 'upload', component: UploadComponent, canActivate: [authGuard] },
  { path: 'flyers', component: FlyersComponent, canActivate: [authGuard] },
  { path: 'profile', component: ProfileComponent, canActivate: [authGuard] },
  { path: '', redirectTo: 'advisor', pathMatch: 'full' },
  { path: '**', redirectTo: 'advisor' },
];
