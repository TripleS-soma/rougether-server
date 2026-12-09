package com.triples.rougether.domain.shop.repository;

import com.triples.rougether.domain.shop.entity.Item;
import jakarta.persistence.LockModeType;
import java.util.List;
import java.util.Optional;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.repository.query.Param;

public interface ItemRepository extends JpaRepository<Item, Long> {

    // 사진 가구 수정본 연결은 DB CAS로 수행해 관리자 변경을 오래된 결과로 덮어쓰지 않음.
    @Modifying(flushAutomatically = true)
    @Query("update Item i set i.assetKey = :newKey where i.id = :id and i.assetKey = :expectedKey")
    int replaceAssetKeyIfUnchanged(@Param("id") Long id, @Param("expectedKey") String expectedKey,
                                  @Param("newKey") String newKey);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select i from Item i where i.assetKey in :keys order by i.id")
    List<Item> findByAssetKeysForUpdate(@Param("keys") List<String> keys);

    List<Item> findByThemeId(Long themeId);

    boolean existsByAssetKey(String assetKey);

    Optional<Item> findByAssetKey(String assetKey);

    // admin 슬롯 편집용: placement_type 조회 + theme fetch join (테마·id 순 정렬).
    @Query("select i from Item i join fetch i.theme where i.placementType = :placementType order by i.theme.id asc, i.id asc")
    List<Item> findByPlacementTypeWithTheme(@Param("placementType") String placementType);

    // admin 카탈로그 화면용: 비활성 포함 전체 + theme fetch join (테마·id 순 정렬).
    @Query("select i from Item i join fetch i.theme order by i.theme.id asc, i.id asc")
    List<Item> findAllWithTheme();

    // 상점 노출용: 활성 테마의 활성 아이템만 + theme fetch join(N+1 회피).
    // spec(domains/shop/features.md) — 테마를 내리면(themes.is_active=false) 그 테마 아이템도 상점에서 숨긴다.
    @Query("select i from Item i join fetch i.theme where i.active = true and i.theme.active = true")
    List<Item> findActiveWithTheme();

    @Query("select i from Item i join fetch i.theme "
            + "where i.active = true and i.theme.active = true and i.theme.id = :themeId")
    List<Item> findActiveWithThemeByThemeId(@Param("themeId") Long themeId);
}
