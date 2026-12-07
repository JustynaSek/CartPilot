import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import {
  FlyersStatus,
  ShoppingAdvice,
  UpdateProfilePayload,
  UserProfile,
} from './models';

@Injectable({ providedIn: 'root' })
export class CartPilotApiService {
  private readonly http = inject(HttpClient);

  getProfile(): Observable<UserProfile> {
    return this.http.get<UserProfile>('/api/profile');
  }

  updateProfile(payload: UpdateProfilePayload): Observable<UserProfile> {
    return this.http.put<UserProfile>('/api/profile', payload);
  }

  askAdvisor(question: string): Observable<ShoppingAdvice> {
    return this.http.post<ShoppingAdvice>('/api/advice', { question });
  }

  getFlyersStatus(): Observable<FlyersStatus> {
    return this.http.get<FlyersStatus>('/api/flyers/status');
  }
}
