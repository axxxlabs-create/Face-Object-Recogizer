from test_review_count import ReviewCountTests
class PhotoReviews(ReviewCountTests):
    def test_photo_review_cycle(self):
        _,pid=self.add_groups(1)[0]
        self.assertEqual(self.lib.photo_review_list(False)['total'],1)
        self.lib.photo_review_action({'photo_id':pid,'reviewed':True})
        self.assertTrue(self.lib.photo_detail(pid)['reviewed'])
        self.assertEqual(self.lib.photo_review_list(True)['total'],1)
        self.lib.photo_review_action({'photo_id':pid,'reviewed':False})
        self.assertEqual(self.lib.photo_review_list(True)['total'],0)
        self.assertFalse(self.lib.photo_detail(pid)['reviewed'])
