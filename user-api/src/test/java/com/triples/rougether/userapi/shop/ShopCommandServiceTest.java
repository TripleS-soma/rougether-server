package com.triples.rougether.userapi.shop;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import com.triples.rougether.common.error.BusinessException;
import com.triples.rougether.domain.member.entity.User;
import com.triples.rougether.domain.member.entity.UserWallet;
import com.triples.rougether.domain.member.repository.UserRepository;
import com.triples.rougether.domain.member.repository.UserWalletRepository;
import com.triples.rougether.domain.shared.CurrencyType;
import com.triples.rougether.domain.shop.entity.Item;
import com.triples.rougether.domain.shop.entity.Theme;
import com.triples.rougether.domain.shop.entity.UserItem;
import com.triples.rougether.domain.shop.repository.ItemRepository;
import com.triples.rougether.domain.shop.repository.UserItemRepository;
import com.triples.rougether.userapi.shop.dto.PurchaseResponse;
import com.triples.rougether.userapi.shop.error.ShopErrorCode;
import com.triples.rougether.userapi.shop.service.ShopCommandService;
import java.time.Instant;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.test.util.ReflectionTestUtils;

@ExtendWith(MockitoExtension.class)
class ShopCommandServiceTest {

    @Mock private ItemRepository itemRepository;
    @Mock private UserItemRepository userItemRepository;
    @Mock private UserWalletRepository userWalletRepository;
    @Mock private UserRepository userRepository;
    @Mock private com.triples.rougether.userapi.wallet.service.WalletHistoryRecorder walletHistoryRecorder;
    @InjectMocks private ShopCommandService shopCommandService;

    private Item purchasableItem(Long id, int price) {
        Item item = mock(Item.class);
        when(item.isActive()).thenReturn(true);
        when(item.getPurchaseCurrencyType()).thenReturn(CurrencyType.DIAMOND);
        when(item.getPriceAmount()).thenReturn(price);
        return item;
    }

    @ParameterizedTest
    @CsvSource({"regular,400", "snowy_christmas_202611,10", "aurora_glacier_202611,10"})
    void 구매하면_테마의_판매가만큼_다이아를_차감하고_아이템을_지급한다(String themeCode, int price) {
        Item item = new Item(new Theme(themeCode, "테마", null, true), "furniture", "positioned",
                null, null, "가구", CurrencyType.DIAMOND, price, "items/test.png", false, true);
        ReflectionTestUtils.setField(item, "id", 100L);
        when(itemRepository.findById(100L)).thenReturn(Optional.of(item));
        when(userItemRepository.existsByUserIdAndItemIdAndDeletedAtIsNull(1L, 100L)).thenReturn(false);
        UserWallet wallet = mock(UserWallet.class);
        when(wallet.getBalance()).thenReturn(500, 500 - price);
        when(wallet.getCurrencyType()).thenReturn(CurrencyType.DIAMOND);
        when(userWalletRepository.findWithLockByUserIdAndCurrencyType(1L, CurrencyType.DIAMOND)).thenReturn(Optional.of(wallet));
        when(userRepository.getReferenceById(1L)).thenReturn(mock(User.class));
        UserItem saved = mock(UserItem.class);
        when(saved.getId()).thenReturn(77L);
        when(saved.getAcquiredAt()).thenReturn(Instant.EPOCH);
        when(userItemRepository.save(any(UserItem.class))).thenReturn(saved);

        PurchaseResponse response = shopCommandService.purchase(1L, 100L);

        verify(wallet).spend(price);
        // 차감과 같은 트랜잭션에서 원장에 SHOP_PURCHASE 사용 기록을 남긴다(#253)
        verify(walletHistoryRecorder).record(wallet, -price,
                com.triples.rougether.domain.shared.WalletHistoryReason.SHOP_PURCHASE,
                com.triples.rougether.domain.member.entity.WalletHistory.SOURCE_ITEM, 100L);
        assertThat(response.userItemId()).isEqualTo(77L);
        assertThat(response.itemId()).isEqualTo(100L);
        assertThat(response.acquiredAt()).isEqualTo(Instant.EPOCH);
        assertThat(response.wallet().currencyType()).isEqualTo(CurrencyType.DIAMOND);
    }

    @Test
    void 잔액이_부족하면_거부하고_차감하지_않는다() {
        Item item = purchasableItem(100L, 400);
        when(itemRepository.findById(100L)).thenReturn(Optional.of(item));
        when(userItemRepository.existsByUserIdAndItemIdAndDeletedAtIsNull(1L, 100L)).thenReturn(false);
        UserWallet wallet = mock(UserWallet.class);
        when(wallet.getBalance()).thenReturn(100);
        when(userWalletRepository.findWithLockByUserIdAndCurrencyType(1L, CurrencyType.DIAMOND)).thenReturn(Optional.of(wallet));

        assertThatThrownBy(() -> shopCommandService.purchase(1L, 100L))
                .isInstanceOf(BusinessException.class)
                .satisfies(e -> assertThat(((BusinessException) e).getErrorCode()).isEqualTo(ShopErrorCode.INSUFFICIENT_BALANCE));
        verify(wallet, never()).spend(anyInt());
        verify(walletHistoryRecorder, never()).record(any(), anyInt(), any(), any(), any());
        verify(userItemRepository, never()).save(any());
    }

    @Test
    void 지갑이_없으면_잔액부족으로_거부한다() {
        Item item = purchasableItem(100L, 400);
        when(itemRepository.findById(100L)).thenReturn(Optional.of(item));
        when(userItemRepository.existsByUserIdAndItemIdAndDeletedAtIsNull(1L, 100L)).thenReturn(false);
        when(userWalletRepository.findWithLockByUserIdAndCurrencyType(1L, CurrencyType.DIAMOND)).thenReturn(Optional.empty());

        assertThatThrownBy(() -> shopCommandService.purchase(1L, 100L))
                .satisfies(e -> assertThat(((BusinessException) e).getErrorCode()).isEqualTo(ShopErrorCode.INSUFFICIENT_BALANCE));
        verify(userItemRepository, never()).save(any());
    }

    @Test
    void 이미_보유한_아이템은_중복_구매를_거부한다() {
        Item item = purchasableItem(100L, 400);
        when(itemRepository.findById(100L)).thenReturn(Optional.of(item));
        when(userItemRepository.existsByUserIdAndItemIdAndDeletedAtIsNull(1L, 100L)).thenReturn(true);

        assertThatThrownBy(() -> shopCommandService.purchase(1L, 100L))
                .satisfies(e -> assertThat(((BusinessException) e).getErrorCode()).isEqualTo(ShopErrorCode.ALREADY_OWNED));
        verify(userItemRepository, never()).save(any());
    }

    @Test
    void 가격이_없는_뽑기_전용_아이템은_구매할_수_없다() {
        Item item = mock(Item.class);
        when(item.isActive()).thenReturn(true);
        when(item.getPurchaseCurrencyType()).thenReturn(CurrencyType.DIAMOND);
        when(item.getPriceAmount()).thenReturn(null);
        when(itemRepository.findById(100L)).thenReturn(Optional.of(item));

        assertThatThrownBy(() -> shopCommandService.purchase(1L, 100L))
                .satisfies(e -> assertThat(((BusinessException) e).getErrorCode()).isEqualTo(ShopErrorCode.ITEM_NOT_PURCHASABLE));
    }

    @Test
    void 캐릭터_악세사리는_직접_구매할_수_없다() {
        Item item = mock(Item.class);
        when(item.isActive()).thenReturn(true);
        when(item.getPlacementType()).thenReturn("character");
        when(itemRepository.findById(100L)).thenReturn(Optional.of(item));

        assertThatThrownBy(() -> shopCommandService.purchase(1L, 100L))
                .isInstanceOf(BusinessException.class)
                .satisfies(e -> assertThat(((BusinessException) e).getErrorCode())
                        .isEqualTo(ShopErrorCode.ITEM_NOT_PURCHASABLE));
        verify(userWalletRepository, never()).findWithLockByUserIdAndCurrencyType(any(), any());
        verify(userItemRepository, never()).save(any());
    }

    @ParameterizedTest
    @CsvSource({"furniture,positioned", "wallpaper,surface_slot", "floor,surface_slot"})
    void 가격이_없는_크리스마스_에셋은_직접_구매할_수_없다(String category, String placementType) {
        Theme theme = new Theme("snowy_christmas_202611", "크리스마스", null, true);
        Item item = new Item(theme, category, placementType, null, null, "이벤트 에셋",
                null, null, "items/christmas/test.png", true, true);
        when(itemRepository.findById(100L)).thenReturn(Optional.of(item));

        assertThatThrownBy(() -> shopCommandService.purchase(1L, 100L))
                .isInstanceOf(BusinessException.class)
                .satisfies(e -> assertThat(((BusinessException) e).getErrorCode())
                        .isEqualTo(ShopErrorCode.ITEM_NOT_PURCHASABLE));

        verifyNoInteractions(userItemRepository, userWalletRepository, userRepository, walletHistoryRecorder);
    }

    @Test
    void 비활성_아이템은_구매할_수_없다() {
        Item item = mock(Item.class);
        when(item.isActive()).thenReturn(false);
        when(itemRepository.findById(100L)).thenReturn(Optional.of(item));

        assertThatThrownBy(() -> shopCommandService.purchase(1L, 100L))
                .satisfies(e -> assertThat(((BusinessException) e).getErrorCode()).isEqualTo(ShopErrorCode.ITEM_NOT_PURCHASABLE));
    }

    @Test
    void 없는_아이템은_404() {
        when(itemRepository.findById(999L)).thenReturn(Optional.empty());

        assertThatThrownBy(() -> shopCommandService.purchase(1L, 999L))
                .satisfies(e -> assertThat(((BusinessException) e).getErrorCode()).isEqualTo(ShopErrorCode.ITEM_NOT_FOUND));
    }
}
