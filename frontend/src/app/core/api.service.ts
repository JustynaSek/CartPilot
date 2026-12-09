import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import {
  FlyersStatus,
  IngestionOutcome,
  InsightsResponse,
  ReceiptReviewResponse,
  ShoppingAdvice,
  ShoppingListResponse,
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

  getShoppingList(): Observable<ShoppingListResponse> {
    return this.http.get<ShoppingListResponse>('/api/shopping-list');
  }

  updateShoppingList(items: string[]): Observable<ShoppingListResponse> {
    return this.http.put<ShoppingListResponse>('/api/shopping-list', { items });
  }

  uploadPhoto(file: File): Observable<IngestionOutcome> {
    const formData = new FormData();
    formData.append('file', file, file.name);
    return this.http.post<IngestionOutcome>('/api/photos', formData);
  }

  uploadPhotosCombined(files: File[]): Observable<IngestionOutcome> {
    const formData = new FormData();
    for (const file of files) {
      formData.append('files', file, file.name);
    }
    return this.http.post<IngestionOutcome>('/api/photos/combined', formData);
  }

  reviewReceipt(
    receiptId: string,
    action: 'confirm' | 'reject',
  ): Observable<ReceiptReviewResponse> {
    return this.http.post<ReceiptReviewResponse>(`/api/receipts/${receiptId}/review`, { action });
  }

  askAdvisor(question: string): Observable<ShoppingAdvice> {
    return this.http.post<ShoppingAdvice>('/api/advice', { question });
  }

  getFlyersStatus(): Observable<FlyersStatus> {
    return this.http.get<FlyersStatus>('/api/flyers/status');
  }

  getInsights(days = 30): Observable<InsightsResponse> {
    return this.http.get<InsightsResponse>(`/api/insights?days=${days}`);
  }
}
