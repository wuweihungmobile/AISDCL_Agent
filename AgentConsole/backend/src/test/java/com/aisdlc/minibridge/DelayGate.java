package com.aisdlc.minibridge;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * 迷你 Bridge 的「回應前先睡」旋鈕共用閘（OI-20261218-016）。
 *
 * <p>為什麼需要：逾時案例讓客戶端先放棄，但伺服器執行緒仍在睡；醒來後照常寫入迷你 Bridge 的狀態，
 * 而那時下一個測試早已 {@code reset()}——遲到的寫入落進別人的測試（CI 上 {@code t-unit} 憑空出現，
 * 201 變 409）。{@link #release()} 於重設時叫醒所有在睡的請求並判其作廢：拋 {@link StaleRequest}，
 * 不得再碰任何狀態。
 */
final class DelayGate {

    /** 請求在睡眠期間迷你 Bridge 被重設：本請求屬於上一個測試。 */
    static final class StaleRequest extends RuntimeException {
        StaleRequest() {
            super("mini bridge reset while this request was delayed");
        }
    }

    private volatile CountDownLatch generation = new CountDownLatch(1);

    void hold(long millis) {
        if (millis <= 0) {
            return;
        }
        CountDownLatch mine = generation;
        try {
            if (mine.await(millis, TimeUnit.MILLISECONDS)) {
                throw new StaleRequest();
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    void release() {
        CountDownLatch stale = generation;
        generation = new CountDownLatch(1);
        stale.countDown();
    }
}
